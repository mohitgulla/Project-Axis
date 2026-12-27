"""What moved net worth: money added, vested shares, retirement contributions and the rest.

Copilot's transactions are sorted into four kinds, first match wins:
- `move`: worth zero. An internal transfer with an equal and opposite one in another account
  within `PAIR_DAYS`. A card payment: money into a card and the same amount out of a bank account,
  when Copilot types at least one side as an internal transfer. A bank transfer that names the
  company of a linked investment account, because those accounts list no transactions. A deposit
  of the proceeds of an employer stock sale in the vault.
- `income` and `spending`: Copilot's own types. A refund lowers spending. Tax payments are
  spending.
- `unclassified`: any other internal transfer, such as a purchase or a payment to a person.

Vested shares are the shares kept times the price on the vest date, from the employer stock files.
Retirement contributions are the pre-tax 401k figures in `tax/<year>/payslips.csv`. A year that
the vault does not have is named, and stays inside the rest.

The rest is the change less all of the above, so the lines always add up to the change. It holds
the market, and also anything these sources miss or date differently. It is an estimate.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from axis.copilot_snapshot import Snapshot, Transaction
from axis.db import ImportStopped
from axis.employer import build_tables, read_files
from axis.estimate import RULES, EstimateStopped, read_payslips

ZERO = Decimal(0)
_CENT = Decimal("0.01")
PAIR_DAYS = 7
SALE_DAYS = 10  # from the trade to the money in the bank
SALE_FEES = Decimal("0.001")  # the most a deposit can be below the sale's proceeds

MOVE, INCOME, SPENDING, UNCLASSIFIED = "move", "income", "spending", "unclassified"
_TRANSFER = "INTERNAL_TRANSFER"
_KINDS = {"INCOME": INCOME, "REGULAR": SPENDING, _TRANSFER: UNCLASSIFIED}

Row = dict[str, object]


@dataclass(frozen=True)
class Employer:
    """`years` are the years with vests in the vault."""

    vests: list[tuple[date, Decimal]]
    sales: list[tuple[date, Decimal]]  # trade date and proceeds
    years: frozenset[int]
    problem: str | None = None


@dataclass(frozen=True)
class Contribution:
    """What went into the 401k after `after`, up to and including `day`."""

    after: date
    day: date
    amount: Decimal


def read_employer(vault: Path) -> Employer:
    try:
        tables = build_tables(read_files(vault))
    except (ImportStopped, OSError):
        return Employer([], [], frozenset(), "Cannot use the employer stock files")
    vests = [
        (
            date.fromisoformat(r["vest_date"]),
            (r["shares_kept"] * r["basis_per_share"]).quantize(_CENT, ROUND_HALF_UP),
        )
        for r in tables["employer_release"]
    ]
    sales = [(date.fromisoformat(r["trade_date"]), r["proceeds"]) for r in tables["employer_sale"]]
    return Employer(vests, sales, frozenset(day.year for day, _ in vests))


def read_contributions(vault: Path) -> tuple[list[Contribution], frozenset[int], list[str]]:
    """Return the contributions, the years they cover and what could not be read."""
    found: list[Contribution] = []
    years, problems = set(), []
    for year, rules in RULES.items():
        path = vault / "tax" / str(year) / "payslips.csv"
        if not path.exists():
            continue
        try:
            slips = [s for s in read_payslips(path, rules) if not s.is_estimate]
        except EstimateStopped as error:
            problems.append(f"Cannot use {error}")
            continue
        except OSError:
            problems.append(f"Cannot open {path.name} for {year}")
            continue
        after, so_far = date(year - 1, 12, 31), ZERO
        for slip in slips:
            total = slip.amounts["pretax_401k"]
            found.append(Contribution(after, slip.pay_date, total - so_far))
            after, so_far = slip.pay_date, total
            years.add(year)
    return found, frozenset(years), problems


def _pairs(rows: list[Transaction], cards: set[str], banks: set[str]) -> set[int]:
    """Return the positions of rows that cancel out as a transfer or a card payment."""
    by_amount: dict[Decimal, list[int]] = defaultdict(list)
    for i, row in enumerate(rows):
        by_amount[row.amount].append(i)
    paired: set[int] = set()

    def fits(a: Transaction, b: Transaction, both: bool) -> bool:
        if a.account_id == b.account_id or abs((a.day - b.day).days) > PAIR_DAYS:
            return False
        if both:
            return b.type == _TRANSFER
        into, out = (a, b) if a.amount < 0 else (b, a)
        return b.type != _TRANSFER and into.account_id in cards and out.account_id in banks

    # Two transfers are the stronger match, so they are paired before any other type is tried.
    for both in (True, False):
        for i, row in enumerate(rows):
            if i in paired or row.type != _TRANSFER or not row.amount:
                continue
            others = [
                j for j in by_amount[-row.amount] if j not in paired and fits(row, rows[j], both)
            ]
            if others:
                paired |= {i, min(others, key=lambda j: (abs((rows[j].day - row.day).days), j))}
    return paired


def classify(
    snapshot: Snapshot, sales: Iterable[tuple[date, Decimal]]
) -> list[tuple[Transaction, str]]:
    """Return every transaction with its kind."""
    rows = sorted(snapshot.transactions or [], key=lambda row: row.day)
    cards = {a.id for a in snapshot.accounts if a.type == "credit"}
    banks = {a.id for a in snapshot.accounts if a.type == "depository"}
    companies = {
        a.institution.lower()
        for a in snapshot.accounts
        if a.type == "investment" and a.institution and not a.manual
    }
    moves = _pairs(rows, cards, banks)
    for i, row in enumerate(rows):
        name = row.name.lower()
        if row.type == _TRANSFER and row.account_id in banks and any(c in name for c in companies):
            moves.add(i)
    for traded, proceeds in sales:
        for i, row in enumerate(rows):
            if (
                i not in moves
                and row.type != "REGULAR"
                and row.account_id in banks
                and traded <= row.day <= traded + timedelta(days=SALE_DAYS)
                and proceeds * (1 - SALE_FEES) <= -row.amount <= proceeds
            ):
                moves.add(i)
                break
    # A type Copilot adds later is not guessed at.
    return [
        (row, MOVE if i in moves else _KINDS.get(row.type, UNCLASSIFIED))
        for i, row in enumerate(rows)
    ]


def _years(years: Iterable[int]) -> str:
    return " and ".join(str(year) for year in sorted(years))


class Moves:
    """Splits a change in net worth into its lines."""

    def __init__(self, vault: Path, snapshot: Snapshot):
        self.employer = read_employer(vault)
        self.contributions, self.pay_years, self.pay_problems = read_contributions(vault)
        self.rows = classify(snapshot, self.employer.sales)

    def between(self, start: date, end: date, change: Decimal) -> Row:
        """Split *change*, from the end of day *start* to the end of day *end*."""
        inside = [(row, kind) for row, kind in self.rows if start < row.day <= end]

        def total(kind: str) -> Decimal:
            return -sum((row.amount for row, k in inside if k == kind), ZERO)

        income, spending, unclassified = total(INCOME), total(SPENDING), total(UNCLASSIFIED)
        years = set(range((start + timedelta(days=1)).year, end.year + 1))
        notes = []

        vested = None
        if years & self.employer.years:
            vested = sum((v for day, v in self.employer.vests if start < day <= end), ZERO)
        if self.employer.problem:
            notes.append(
                f"{self.employer.problem}, so vested shares are inside the market change line."
            )
        elif missing := years - self.employer.years:
            notes.append(
                f"The vault has no vests for {_years(missing)}. Any are inside the market change "
                "line."
            )

        retirement = None
        if years & self.pay_years:
            whole = [c for c in self.contributions if start <= c.after and c.day <= end]
            retirement = sum((c.amount for c in whole), ZERO)
            last = max(c.day for c in self.contributions)
            notes.append(
                "Retirement contributions count the payslip periods wholly inside the range. The "
                f"vault's last payslip is from {last:%b} {last.day}, {last.year}. Any others are "
                "inside the market change line."
            )
        notes += [f"{problem}." for problem in self.pay_problems]
        if missing := years - self.pay_years:
            notes.append(
                f"The vault has no usable payslips for {_years(missing)}, so retirement "
                "contributions are inside the market change line."
            )

        added = income + spending
        known = added + (vested or ZERO) + (retirement or ZERO) + unclassified
        return {
            "added": added,
            "income": income,
            "spending": spending,
            "vested": vested,
            "retirement": retirement,
            "unclassified": unclassified,
            "unclassified_count": sum(kind == UNCLASSIFIED for _, kind in inside),
            "rest": change - known,
            "notes": notes,
        }
