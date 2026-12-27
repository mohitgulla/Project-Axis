"""What the Net Worth tab shows: the latest Copilot snapshot plus the accounts kept by hand.

It reads the newest dated folder in `library/snapshots/copilot/` and `manual_accounts.csv`. That
file has one row per account that Copilot does not cover:
- `name`, `note`
- `group`: one of the names in `GROUPS`
- `currency`: three capital letters
- `amount`, `as_of`: the balance in that currency, and its date
- `usd_per_unit`, `rate_date`, `rate_source`: the exchange rate used. Nothing here fetches one.

Total and groups are the sum of the accounts. The history is Copilot's own daily figure plus the
hand-kept accounts at today's dollar amount. When Copilot's accounts do not add up to its own net
worth for the day of the snapshot, both figures are returned so the page can say so.

Each range also has `moves`, from `axis.tower_moves`: how much of its change was money added.
A snapshot saved without transactions has none, and `moves_problem` says so.

An account type that is not in `KINDS` stops the snapshot from being used. A day with no figure
stays empty. Problems name the file, row or account type, never a value.
"""

import re
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from axis.copilot_snapshot import START, Account, Snapshot, SnapshotError, dates, load
from axis.estimate import EstimateStopped, Reader, read_rows
from axis.mask import mask_text
from axis.tower_moves import Moves

CADENCE_S = 86_400  # Copilot is pulled once a day
SNAPSHOTS = "library/snapshots/copilot"
MANUAL_FILE = "manual_accounts.csv"
MANUAL_COLUMNS = "name,group,currency,amount,as_of,usd_per_unit,rate_date,rate_source,note"

EMPLOYER, CARDS = "employer stock", "credit cards"
GROUPS = ("cash", "taxable investments", EMPLOYER, "retirement", CARDS)
# Copilot's (type, subtype) to group. Add a pair here when a new kind of account is linked.
KINDS = {
    ("depository", "checking"): "cash",
    ("depository", "savings"): "cash",
    ("investment", "brokerage"): "taxable investments",
    ("investment", "401k"): "retirement",
    ("investment", "roth"): "retirement",
    ("credit", "credit card"): CARDS,
}
NO_TRANSACTIONS = "This Copilot snapshot has no transactions. The next daily pull adds them."
RANGES = ("1D", "1W", "1M", "3M", "YTD", "1Y", "ALL")

ZERO = Decimal(0)
_CENT = Decimal("0.01")
_RATE = re.compile(r"[0-9]+(\.[0-9]+)?")

Row = dict[str, object]


class NoGroup(RuntimeError):
    """An account whose type has no group."""


@dataclass(frozen=True)
class Item:
    """One account as shown. `value` is in dollars, and negative for a debt."""

    group: str
    value: Decimal
    row: Row


def _group(account: Account) -> str:
    if (group := KINDS.get((account.type, account.subtype))) is not None:
        return group
    # Copilot has no type for employer stock: it is an "other" account that the owner keeps by hand.
    by_hand = (account.type, account.subtype, account.manual) == ("investment", "other", True)
    if by_hand and re.search(r"\bRSU\b", account.name):
        return EMPLOYER
    raise NoGroup(f"an account of type {account.type}, {account.subtype or 'no subtype'}")


def _item(account: Account) -> Item:
    group = _group(account)
    value = -account.balance if group == CARDS else account.balance
    return Item(
        group,
        value,
        {
            "name": mask_text(account.name),
            "last4": account.last4,
            "value": value,
            "by_hand": account.manual,
            "manual": None,
        },
    )


def _manual(read: Reader) -> Item:
    group = read.row["group"]
    if group not in GROUPS:
        raise read.stop(f"group must be one of: {', '.join(GROUPS)}")
    if not re.fullmatch(r"[A-Z]{3}", read.row["currency"]):
        raise read.stop("cannot read currency")
    rate = Decimal(read.row["usd_per_unit"]) if _RATE.fullmatch(read.row["usd_per_unit"]) else ZERO
    if not rate:
        raise read.stop("cannot read usd_per_unit")
    amount = read.number("amount")
    dollars = (amount * rate).quantize(_CENT, ROUND_HALF_UP)
    value = -dollars if group == CARDS else dollars
    own = {
        "currency": read.row["currency"],
        "amount": amount,
        "as_of": read.day("as_of").isoformat(),
        "rate_date": read.day("rate_date").isoformat(),
        "rate_source": mask_text(read.text("rate_source")),
    }
    name = mask_text(read.text("name"))
    return Item(
        group,
        value,
        {"name": name, "last4": "", "value": value, "by_hand": False, "manual": own},
    )


def _read_manual(vault: Path) -> tuple[list[Item], str | None]:
    path = vault / MANUAL_FILE
    try:
        if not path.exists():
            return [], f"{MANUAL_FILE} is missing"
        return [_manual(read) for read in read_rows(path, MANUAL_COLUMNS.split(","))], None
    except EstimateStopped as error:
        return [], f"Cannot use {error}"
    except OSError:
        return [], f"Cannot open {MANUAL_FILE}"


def _read_copilot(vault: Path) -> tuple[date | None, Snapshot | None, list[Item], str | None]:
    """Return the newest snapshot's day, the snapshot and its accounts, or why there are none.
    An older snapshot never takes the place of one that cannot be used."""
    try:
        saved = dates(vault)
    except OSError:
        return None, None, [], f"Cannot open {SNAPSHOTS}"
    if not saved:
        return None, None, [], f"Waiting for the first Copilot snapshot: {SNAPSHOTS}"
    name = saved[-1]
    try:
        day = date.fromisoformat(name)
        snapshot = load(vault, name)
        for known in snapshot.history:
            date.fromisoformat(known)
        items = [_item(a) for a in snapshot.accounts if not a.hidden and not a.closed]
    except SnapshotError as error:
        return None, None, [], f"Cannot use the Copilot data: {error}"
    except ValueError:
        return None, None, [], f"Cannot use the Copilot snapshot {name}: cannot read a date"
    except NoGroup as error:
        return None, None, [], f"Cannot use the Copilot snapshot {name}: no group for {error}"
    return day, snapshot, items, None


def _worth(snapshot: Snapshot, day: date) -> Decimal | None:
    """Copilot's own net worth for a day. None when it gives no figure, never 0."""
    assets, debt = snapshot.history.get(day.isoformat(), (None, None))
    return None if assets is None or debt is None else assets - debt


def _months_before(day: date, months: int) -> date:
    """The same day of an earlier month, or that month's last day if it is shorter."""
    index = day.year * 12 + day.month - 1 - months
    first = date(index // 12, index % 12 + 1, 1)
    last = (first + timedelta(days=31)).replace(day=1) - timedelta(days=1)
    return min(first + timedelta(days=day.day - 1), last)


def _starts(end: date) -> dict[str, date]:
    starts = {
        "1D": end - timedelta(days=1),
        "1W": end - timedelta(days=7),
        "1M": _months_before(end, 1),
        "3M": _months_before(end, 3),
        "YTD": date(end.year, 1, 1),
        "1Y": _months_before(end, 12),
        "ALL": START,
    }
    return {name: max(starts[name], START) for name in RANGES}


def _ranges(history: list[tuple[date, Decimal | None]], moves: Moves | None) -> list[Row]:
    """Return each range's change. A range whose first day has no figure starts on the next one."""
    known = [(day, value) for day, value in history if value is not None]
    if not known:
        return []
    end, last = known[-1]
    rows = []
    for name, asked in _starts(end).items():
        start, first = next(point for point in known if point[0] >= asked)
        change = last - first
        share = (change / first).quantize(Decimal("0.0001")) if first > 0 else None
        rows.append(
            {
                "name": name,
                "start": start.isoformat(),
                "end": end.isoformat(),
                "start_value": first,
                "change": change,
                "share": share,
                "moves": moves.between(start, end, change) if moves else None,
            }
        )
    return rows


def _groups(items: list[Item]) -> list[Row]:
    rows = []
    for name in GROUPS:
        mine = sorted((i for i in items if i.group == name), key=lambda i: -abs(i.value))
        rows.append(
            {
                "name": name,
                "debt": name == CARDS,
                "value": sum((i.value for i in mine), ZERO),
                "accounts": [i.row for i in mine],
            }
        )
    return rows


def net_worth(vault: Path) -> Row:
    """Return the whole tab."""
    day, snapshot, linked, copilot_problem = _read_copilot(vault)
    manual, manual_problem = _read_manual(vault)
    by_hand = sum((i.value for i in manual), ZERO)
    body = {
        **unavailable(None),
        "copilot_problem": copilot_problem,
        "manual_problem": manual_problem,
        "manual_total": by_hand if manual else None,
        "groups": _groups(linked + manual),
    }
    if day is None or snapshot is None:
        return body

    ours, theirs = sum((i.value for i in linked), ZERO), _worth(snapshot, day)
    days = [START + timedelta(days=n) for n in range((day - START).days + 1)]
    history = [
        (d, None if (worth := _worth(snapshot, d)) is None else worth + by_hand) for d in days
    ]
    with_transactions = snapshot.transactions is not None
    return {
        **body,
        "as_of": day.isoformat(),
        "moves_problem": None if with_transactions else NO_TRANSACTIONS,
        "total": ours + by_hand,
        "check": {
            "matches": ours == theirs,
            "accounts": ours,
            "copilot": theirs,
            "difference": None if theirs is None else ours - theirs,
        },
        "ranges": _ranges(history, Moves(vault, snapshot) if with_transactions else None),
        "history": [{"day": d.isoformat(), "value": value} for d, value in history],
        "days_without_figure": sum(value is None for _, value in history),
    }


def unavailable(problem: str | None) -> Row:
    """Return the tab without any figures, and why."""
    return {
        "sample": False,
        "as_of": None,
        "cadence_s": CADENCE_S,
        "problem": problem,
        "copilot_problem": None,
        "manual_problem": None,
        "moves_problem": None,
        "manual_total": None,
        "total": None,
        "check": None,
        "ranges": [],
        "history": [],
        "days_without_figure": 0,
        "groups": [],
    }
