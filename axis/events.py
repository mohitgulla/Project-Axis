"""Give every non-trade activity row a meaning and pair the rows that belong together.

`axis.activity` runs this inside its import, so an unknown type stops the import. The
`activity_event` table holds one row per event:
- `kind`: what the row is. See `TYPES`.
- `income`: `taxable`, `not_taxable` (earned in an IRA) or `none` (not income).
  `taxable` means it is reported on a 1099. The 1099 decides how much is taxed.
- `quantity_change`: shares or contracts, negative when they leave. Closing a written
  option is positive.
- `partner_id`: the other side of a transfer, split or contract adjustment, or the stock
  trade of an exercise or assignment. Both rows point at each other.
- `open_reason`: why something is still missing, or empty.

A transfer, split or contract adjustment is not a sale. Its lots keep their basis and dates.
"""

import re
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass

from axis.db import ImportStopped

TRADES = {"Buy", "Sell", "BTO", "STC", "STO", "BTC"}


@dataclass(frozen=True)
class Type:
    kind: str
    form: str  # "cash", "shares" or "either"
    income: bool = False
    ira_only: bool = False
    open_reason: str = ""


TYPES = {
    "CDIV": Type("dividend", "cash", income=True),
    "MDIV": Type("substitute_payment", "cash", income=True),  # 1099-MISC, not a dividend
    "INT": Type("interest", "cash", income=True),
    "GDBP": Type("interest", "cash", income=True),  # Gold deposit boost, on the 1099-INT
    "ABIP": Type("bonus", "cash", income=True),  # account transfer bonus, on the 1099-MISC
    "MTCH": Type("ira_match", "cash", income=True, ira_only=True),
    "MINT": Type("margin_interest", "cash"),
    "GOLD": Type("fee", "cash"),
    "ADVFEE": Type("fee", "cash"),
    "GMPC": Type("fee_credit", "cash"),  # Gold plan credit, on no 1099
    "ACH": Type("bank_transfer", "cash"),
    "ACATI": Type("broker_transfer", "cash"),  # shares would need a basis, so they stop
    "DRFRO": Type("ira_rollover", "cash", ira_only=True),
    "FUTSWP": Type(
        "event_contract_transfer",
        "cash",
        open_reason="the event contracts account has no file, so its results are missing too",
    ),
    "ITRF": Type("own_transfer", "either"),
    "OEXP": Type("option_expiry", "shares"),
    "OASGN": Type("option_assignment", "shares"),
    "OEXCS": Type("option_exercise", "shares"),
    "OCA": Type("contract_adjustment", "shares"),
    "SPR": Type("split", "shares"),
    "SOFF": Type(
        "spin_off", "shares", open_reason="the file gives no basis for the shares received"
    ),
}
OPTION_STOCK_TRADE = "option_stock_trade"

_CONTRACT = re.compile(
    r"(?P<root>[A-Z.]+)[0-9]* (?P<terms>[0-9/]+ (?P<right>Call|Put) \$(?P<strike>[0-9,.]+))"
)
_STOCK_NOTE = re.compile(r"\n([0-9]+) (\S+) Options? (Assigned|Exercised)\s*$")
_STOCK_SIDE = {
    ("OASGN", "Put"): "Buy",
    ("OASGN", "Call"): "Sell",
    ("OEXCS", "Call"): "Buy",
    ("OEXCS", "Put"): "Sell",
}

SCHEMA = """CREATE TABLE IF NOT EXISTS activity_event (
    activity_id INTEGER PRIMARY KEY REFERENCES activity (id),
    kind TEXT NOT NULL,
    income TEXT NOT NULL CHECK (income IN ('taxable', 'not_taxable', 'none')),
    quantity_change TEXT,
    partner_id INTEGER UNIQUE REFERENCES activity (id),
    open_reason TEXT NOT NULL
) STRICT"""


@dataclass
class Event:
    id: int
    account: str
    date: str
    instrument: str
    description: str
    code: str
    quantity: str | None
    suffix: str
    price: str | None
    amount: str | None
    where: str
    kind: str = ""
    income: str = "none"
    partner: int | None = None
    open_reason: str = ""

    @property
    def leaves(self) -> bool:
        return self.suffix == "S" if self.quantity else (self.amount or "").startswith("-")

    @property
    def quantity_change(self) -> str | None:
        if self.kind == OPTION_STOCK_TRADE or not self.quantity:
            return None
        return f"-{self.quantity}" if self.suffix else self.quantity


def _read(conn: sqlite3.Connection) -> list[Event]:
    rows = conn.execute(
        "SELECT id, account, activity_date, instrument, description, trans_code, quantity,"
        " quantity_suffix, price, amount,"
        " (SELECT f.path || ' row ' || s.row_number FROM activity_source s"
        "  JOIN activity_file f ON f.id = s.file_id WHERE s.activity_id = activity.id"
        "  ORDER BY f.id LIMIT 1)"
        " FROM activity ORDER BY account, activity_date, id"
    )
    return [Event(*row) for row in rows]


def _classify(event: Event, iras: set[str]) -> None:
    kind = TYPES.get(event.code)
    if not kind:
        raise ImportStopped(f"{event.where}: unknown Trans Code")
    is_cash = event.amount is not None and event.quantity is None
    is_shares = event.quantity is not None and event.amount is None and event.instrument
    if not (is_cash and kind.form != "shares" or is_shares and kind.form != "cash"):
        raise ImportStopped(f"{event.where}: quantity or amount does not fit its Trans Code")
    # Assignment closes a written option and exercise closes a bought one.
    if event.code in ("OASGN", "OEXCS") and (event.code == "OEXCS") != event.leaves:
        raise ImportStopped(f"{event.where}: quantity has the wrong sign for its Trans Code")
    if kind.ira_only and event.account not in iras:
        raise ImportStopped(f"{event.where}: an IRA row in an account that is not an IRA")
    event.kind = kind.kind
    event.open_reason = kind.open_reason
    if kind.income:
        event.income = "not_taxable" if event.account in iras else "taxable"


def _pair(
    left: Iterable[Event],
    right: Iterable[Event],
    key: Callable[[Event], Hashable],
    same: Callable[[Event], Hashable],
    missing: Callable[[Event], str],
    two_accounts: bool = False,
) -> None:
    """Pair rows with the same key, but only when there is one possible answer.

    `same` says which rows are interchangeable: with equal counts, one side being all the
    same is enough. Everything else stays open with a reason.
    """
    groups: dict[Hashable, tuple[list[Event], list[Event]]] = defaultdict(lambda: ([], []))
    for side, events in enumerate((left, right)):
        for event in events:
            groups[key(event)][side].append(event)
    for one, two in groups.values():
        alike = [len({same(event) for event in side}) <= 1 for side in (one, two)]
        clear = any(alike) if len(one) == len(two) else all(alike)
        if two_accounts and {e.account for e in one} & {e.account for e in two}:
            clear = False
        if one and two and not clear:
            for event in one + two:
                event.open_reason = "more than one possible match"
            continue
        for a, b in zip(one, two, strict=False):
            a.partner, b.partner = b.id, a.id
        paired = min(len(one), len(two))
        for event in one[paired:] + two[paired:]:
            event.open_reason = missing(event)


def _pair_sides(events: list[Event], code: str, **rules) -> None:
    rows = [event for event in events if event.code == code]
    _pair([e for e in rows if e.leaves], [e for e in rows if not e.leaves], **rules)


def _contract(event: Event) -> re.Match:
    match = _CONTRACT.fullmatch(event.description.strip())
    if not match:
        raise ImportStopped(f"{event.where}: cannot read the option contract")
    return match


def _strike(event: Event) -> str:
    whole, _, cents = _contract(event)["strike"].replace(",", "").partition(".")
    return f"{whole}.{cents.rstrip('0')}".rstrip(".")


def _link_options(events: list[Event], trades: list[Event]) -> None:
    """Link each exercise or assignment to the stock trade that names it."""

    def key(event: Event) -> Hashable:
        note = _STOCK_NOTE.search(event.description)
        if event.code in ("Buy", "Sell"):
            count, ticker, word = note.groups()
            terms = (event.code, event.price)
        else:
            count, ticker = event.quantity, event.instrument
            word = "Assigned" if event.code == "OASGN" else "Exercised"
            terms = (_STOCK_SIDE[event.code, _contract(event)["right"]], _strike(event))
        return (event.account, event.date, count, ticker, word, *terms)

    _pair(
        [event for event in events if event.code in ("OASGN", "OEXCS")],
        trades,
        key=key,
        same=lambda e: e.amount if e.kind == OPTION_STOCK_TRADE else e.description,
        missing=lambda e: (
            "no exercise or assignment row"
            if e.kind == OPTION_STOCK_TRADE
            else "no matching stock trade"
        ),
    )


def _write(conn: sqlite3.Connection, events: list[Event]) -> None:
    """Replace the table, but leave the database untouched when nothing changed."""
    rows = sorted(
        (e.id, e.kind, e.income, e.quantity_change, e.partner, e.open_reason) for e in events
    )
    conn.execute(SCHEMA)
    if conn.execute("SELECT * FROM activity_event ORDER BY activity_id").fetchall() != rows:
        conn.execute("DELETE FROM activity_event")
        conn.executemany("INSERT INTO activity_event VALUES (?, ?, ?, ?, ?, ?)", rows)


def build_events(conn: sqlite3.Connection, accounts: Iterable[str], iras: set[str]) -> list[str]:
    """Fill `activity_event` from every stored row and return a masked summary."""
    rows = _read(conn)
    spans: dict[str, tuple[str, str]] = {}
    for row in rows:
        first, last = spans.get(row.account, (row.date, row.date))
        spans[row.account] = (min(first, row.date), max(last, row.date))

    def no_other_side(event: Event) -> str:
        gaps = [
            f"..{account}"
            for account in accounts
            if account != event.account
            and not (account in spans and spans[account][0] <= event.date <= spans[account][1])
        ]
        cause = f"; no file covers this date for {', '.join(gaps)}" if gaps else ""
        return f"no other side{cause}"

    events = [row for row in rows if row.code not in TRADES]
    for event in events:
        _classify(event, iras)
    trades = [
        row for row in rows if row.code in ("Buy", "Sell") and _STOCK_NOTE.search(row.description)
    ]
    for trade in trades:
        trade.kind = OPTION_STOCK_TRADE

    _pair_sides(
        events,
        "ITRF",
        key=lambda e: (
            (e.date, e.instrument, e.description, e.quantity)
            if e.quantity
            else (e.date, e.amount.lstrip("-"))
        ),
        same=lambda e: e.account,
        missing=no_other_side,
        two_accounts=True,
    )
    _pair_sides(
        events,
        "SPR",
        key=lambda e: (e.account, e.date, e.instrument),
        same=lambda e: e.id,
        missing=lambda e: "no other side",
    )
    _pair_sides(
        events,
        "OCA",
        key=lambda e: (e.account, e.date, _contract(e)["root"], _contract(e)["terms"], e.quantity),
        same=lambda e: e.description,
        missing=lambda e: "no other side",
    )
    _link_options(events, trades)
    _write(conn, events + trades)
    return _summary(events, trades)


def _summary(events: list[Event], trades: list[Event]) -> list[str]:
    if not events and not trades:
        return []
    kinds = Counter(event.kind for event in events)
    pairs = Counter(event.kind for event in events if event.partner)
    for kind in ("own_transfer", "split", "contract_adjustment"):
        pairs[kind] //= 2  # both sides are events
    still_open = [event for event in events + trades if event.open_reason]
    lines = [
        "meanings: " + ", ".join(f"{kind} {n}" for kind, n in sorted(kinds.items())),
        "pairs: " + (", ".join(f"{kind} {n}" for kind, n in sorted(pairs.items()) if n) or "none"),
        f"open: {len(still_open)}",
    ]
    lines += [
        f"  OPEN ..{e.account} {e.date} {e.kind}, {e.where}: {e.open_reason}" for e in still_open
    ]
    return lines
