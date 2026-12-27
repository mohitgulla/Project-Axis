"""Read saved Copilot Money snapshots and compare two of them.

    uv run python -m axis.copilot_snapshot 2026-12-24 2026-12-26

A snapshot is a dated folder in `library/snapshots/copilot/`. The first one is CSV files; later
ones are the connector's own JSON answers, saved by `axis.copilot`. The report shows counts,
account types and last four digits. It never shows an amount, a quantity or a ticker.
"""

import csv
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from axis.mask import last4
from axis.vault import VaultError, open_vault

START = date(2025, 1, 1)  # the owner's choice: nothing earlier is shown or pulled
DEBT_TYPES = {"credit", "loan"}
COUNT_KINDS = {
    "INTERNAL_TRANSFER": "transfers_2026_all.csv",
    "INCOME": "income_transactions_2026.csv",
}
TRANSACTIONS = "transactions.json"
_DATED = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class SnapshotError(RuntimeError):
    """A snapshot is missing or incomplete. The message holds no value from it."""


@dataclass(frozen=True)
class Account:
    type: str
    subtype: str
    last4: str
    balance: Decimal
    hidden: bool
    closed: bool
    manual: bool  # the owner updates it by hand in Copilot
    name: str
    id: str = ""  # Copilot's own; two cards can have the same last four digits
    institution: str = ""

    @property
    def label(self) -> str:
        return f"{self.subtype} {'..' + self.last4 if self.last4 else '(no number)'}"


@dataclass(frozen=True)
class Transaction:
    """One transaction. `amount` is Copilot's: positive when money leaves the account."""

    day: date
    amount: Decimal
    type: str  # REGULAR, INCOME or INTERNAL_TRANSFER
    name: str
    account_id: str


@dataclass(frozen=True)
class Snapshot:
    accounts: list[Account]
    holdings: dict[tuple[str, str, str], Decimal]  # (last4, type, symbol) to quantity
    history: dict[str, tuple[Decimal | None, Decimal | None]]  # day to (assets, debt)
    counts: dict[tuple[str, str], int]  # (kind, last day counted) to number of transactions
    transactions: list[Transaction] | None = None  # None in a snapshot saved without them


def root(vault: Path) -> Path:
    return vault / "library" / "snapshots" / "copilot"


def dates(vault: Path) -> list[str]:
    """Return the dates of the saved snapshots, oldest first."""
    folder = root(vault)
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if _DATED.fullmatch(p.name))


def _number(value: object) -> Decimal | None:
    return None if value in (None, "") else Decimal(str(value))


def _from_csv(folder: Path) -> Snapshot:
    def rows(name: str) -> list[dict[str, str]]:
        with (folder / name).open(newline="") as file:
            return list(csv.DictReader(file))

    return Snapshot(
        accounts=[
            Account(
                r["type"],
                r["subtype"],
                last4(r["mask_last4"]),
                Decimal(r["balance"]),
                r["hidden"] == "true",
                r["closed"] == "true",
                r["is_manual"] == "true",
                r["name"],
            )
            for r in rows("accounts.csv")
        ],
        holdings={
            (last4(r["account_last4"]), r["security_type"], r["symbol"]): Decimal(r["quantity"])
            for r in rows("holdings.csv")
        },
        history={
            r["date"][:10]: (_number(r["assets"]), _number(r["debt"]))
            for r in rows("networth_history_all.csv")
        },
        counts={(kind, folder.name): len(rows(name)) for kind, name in COUNT_KINDS.items()},
    )


def _from_json(folder: Path) -> Snapshot:
    def answer(name: str):
        return json.loads((folder / f"{name}.json").read_text(), parse_float=Decimal)

    transactions = None
    if (folder / TRANSACTIONS).is_file():
        transactions = [
            Transaction(
                date.fromisoformat(t["date"]),
                Decimal(t["amount"]),
                t["type"],
                t["name"],
                t["account_id"],
            )
            for t in json.loads((folder / TRANSACTIONS).read_text())
        ]
    accounts = answer("accounts")["accounts"]
    number = {a["id"]: last4(a["mask"] or "") for a in accounts}
    return Snapshot(
        accounts=[
            Account(
                a["type"],
                a["subType"] or "",
                number[a["id"]],
                Decimal(a["balance"]),
                a["isUserHidden"],
                a["isUserClosed"],
                a["isManual"],
                a["name"],
                a["id"],
                (a.get("institution") or {}).get("name") or "",
            )
            for a in accounts
        ],
        holdings={
            (
                number[h["account"]["id"]],
                h["security"]["type"],
                h["security"]["symbol"] or h["security"]["name"],
            ): Decimal(h["quantity"])
            for h in answer("holdings")["holdings"]
        },
        history={
            p["date"][:10]: (_number(p["assets"]), _number(p["debt"]))
            for p in answer("networth_history")
        },
        counts={
            (c["kind"], c["through"]): c["answer"]["transactionsCount"]
            for c in answer("transaction_counts")
        },
        transactions=transactions,
    )


def load(vault: Path, day: str) -> Snapshot:
    folder = root(vault) / day
    try:
        if (folder / "accounts.json").is_file():
            return _from_json(folder)
        return _from_csv(folder)
    except (OSError, KeyError, TypeError, ValueError, ArithmeticError) as error:
        raise SnapshotError(f"snapshot {day} is missing or incomplete") from error


def totals_match(snapshot: Snapshot) -> bool:
    """Do the account balances add up to the last day's assets and debt?"""
    if not snapshot.history:
        return False
    sums = {True: Decimal(0), False: Decimal(0)}
    for account in snapshot.accounts:
        if not account.hidden:
            sums[account.type in DEBT_TYPES] += account.balance
    return (sums[False], sums[True]) == snapshot.history[max(snapshot.history)]


def _list(items: list[str]) -> str:
    return f"{len(items)}" + (f" ({', '.join(sorted(items))})" if items else "")


def compare(old: Snapshot, new: Snapshot) -> list[str]:
    """Return the differences, one per line, without amounts, quantities or tickers."""
    # Names are left out: Copilot lets the owner rename an account. Two accounts can share a
    # label, so balances are compared as groups.
    before = Counter((a.type, a.label) for a in old.accounts)
    after = Counter((a.type, a.label) for a in new.accounts)

    def balances(snapshot: Snapshot, key: tuple[str, str]) -> list[Decimal]:
        return sorted(a.balance for a in snapshot.accounts if (a.type, a.label) == key)

    moved = [k[1] for k in before if k in after and balances(old, k) != balances(new, k)]
    shared = old.holdings.keys() & new.holdings.keys()

    def places(keys) -> str:
        found = Counter(
            f"{kind} {'..' + number if number else '(no number)'}" for number, kind, _ in keys
        )
        return f"{sum(found.values())}" + (
            f" ({', '.join(f'{n} x {k}' for k, n in sorted(found.items()))})" if found else ""
        )

    days = old.history.keys() & new.history.keys()
    lines = [
        f"accounts: {len(old.accounts)} before, {len(new.accounts)} now",
        f"  added: {_list([k[1] for k in (after - before).elements()])}",
        f"  gone: {_list([k[1] for k in (before - after).elements()])}",
        f"  balance changed: {_list(moved)}",
        f"holdings: {len(old.holdings)} before, {len(new.holdings)} now",
        f"  added: {places(new.holdings.keys() - old.holdings.keys())}",
        f"  gone: {places(old.holdings.keys() - new.holdings.keys())}",
        f"  quantity changed: {places([k for k in shared if old.holdings[k] != new.holdings[k]])}",
        f"net worth history: {len(old.history)} days before, {len(new.history)} now",
        f"  days gone: {len(old.history.keys() - new.history.keys())}",
        f"  days restated: {_list([d for d in days if old.history[d] != new.history[d]])}",
        f"balances add up to net worth: {'yes' if totals_match(new) else 'NO'}",
    ]
    both = sorted(old.counts.keys() & new.counts.keys())
    for kind, through in both:
        a, b = old.counts[kind, through], new.counts[kind, through]
        lines.append(f"{kind.lower()} transactions through {through}: {a} before, {b} now")
    if not both:
        lines.append("transaction counts: no shared period to compare")
    return lines


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: python -m axis.copilot_snapshot OLD_DATE NEW_DATE", file=sys.stderr)
        return 2
    try:
        first, second = (date.fromisoformat(a).isoformat() for a in argv)
        vault = open_vault()
        lines = compare(load(vault, first), load(vault, second))
    except ValueError:
        print("dates are written YYYY-MM-DD", file=sys.stderr)
        return 2
    except (SnapshotError, VaultError) as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
