"""What the Projection screen shows: net worth through 2028 in a low, a middle and a high case.

`axis.projection` does the calculation. This module collects its inputs from the vault:
- Balances: the Net Worth tab's groups, on the day of the latest Copilot snapshot.
- Take-home pay: Copilot's payroll deposits in the 12 months up to that day. A deposit more than
  `ONE_OFF` times the median one is left out, because shares can be paid out through payroll.
- Spending: Copilot's spending in the same 12 months, without income tax payments.
- `projection_assumptions.csv`: `name,low,middle,high,reason`, one row per name in `ASSUMPTIONS`,
  in percent a year. The owner changes it without code.
- `goals.csv`: `goal,amount_usd,by_date,set_on,note`. The goal is always `net_worth`.
- `library/derived/tax/tax_estimate_<year>.csv`: 401k contributions, and the tax due in April.
- `unvested_shares.csv`: `vest_date,shares,status,source`, one row per vest, before withholding.
  The price is the one in the snapshot. The share withheld is that of the last 12 months' vests.

Without balances, pay, spending or assumptions there is no projection. Anything else that is
missing is left out of every case and named. Problems name the file and row, never a value.
"""

import re
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from axis.copilot_snapshot import Snapshot, load
from axis.db import ImportStopped
from axis.employer import build_tables, read_files
from axis.estimate import EstimateStopped, read_rows
from axis.projection import Dated, Point, Rates, Start, cents, project
from axis.tower_moves import INCOME, SPENDING, UNCLASSIFIED, classify, read_employer
from axis.tower_net_worth import CADENCE_S, CARDS, EMPLOYER, months_before, net_worth
from axis.tower_taxes import TAX_LINES

END = date(2028, 12, 31)  # the owner's choice
CASES = ("low", "middle", "high")
ASSUMPTIONS_FILE = "projection_assumptions.csv"
# Name in the file: field in `Rates`.
ASSUMPTIONS = {
    "stock_growth": "stocks",
    "employer_stock_growth": "employer",
    "cash_growth": "cash",
    "salary_growth": "pay",
    "spending_growth": "spending",
}
GOALS_FILE = "goals.csv"
UNVESTED_FILE = "unvested_shares.csv"
TAX_FILE = "library/derived/tax/tax_estimate_{}.csv"
CONTRIBUTIONS_LINE, BALANCE_LINE = "Less 401k pre-tax", TAX_LINES[2]

ONE_OFF = 3
_TAX_PAYMENT = re.compile(r"\birs\b|usataxpymt|\btreas tax\b|\bfranchise tax\b", re.IGNORECASE)
_PERCENT = Decimal(100)
ZERO = Decimal(0)

Row = dict[str, object]


class Missing(RuntimeError):
    """A figure is not there. The message says which, and holds no value."""


def _day(day: date) -> str:
    return f"{day:%b} {day.day}, {day.year}"


def _rows(vault: Path, file: str, columns: str) -> list:
    if not (vault / file).exists():
        raise Missing(f"{file} is missing")
    try:
        return read_rows(vault / file, columns.split(","))
    except EstimateStopped as error:
        raise Missing(f"Cannot use {error}") from None
    except OSError:
        raise Missing(f"Cannot open {file}") from None


def read_assumptions(vault: Path) -> tuple[dict[str, Rates], list[Row]]:
    """Return the rates of each case, and the rows as shown."""
    found: dict[str, Row] = {}
    try:
        for read in _rows(vault, ASSUMPTIONS_FILE, "name,low,middle,high,reason"):
            name = read.text("name")
            if name not in ASSUMPTIONS or name in found:
                raise read.stop(f"name must be one of these, once: {', '.join(ASSUMPTIONS)}")
            values = [read.number(case, signed=True) for case in CASES]
            if not all(-_PERCENT < value <= _PERCENT for value in values):
                raise read.stop("a rate must be above -100 and at most 100")
            # Spending more gives a lower net worth, so its low case has the highest rate.
            if values != sorted(values, reverse=name == "spending_growth"):
                raise read.stop("low, middle and high are not in order")
            found[name] = {"name": name, "reason": read.text("reason")} | dict(
                zip(CASES, values, strict=True)
            )
    except EstimateStopped as error:
        raise Missing(f"Cannot use {error}") from None
    if absent := [name for name in ASSUMPTIONS if name not in found]:
        raise Missing(f"{ASSUMPTIONS_FILE}: no row for {', '.join(absent)}")
    rates = {
        case: Rates(**{field: found[name][case] / _PERCENT for name, field in ASSUMPTIONS.items()})
        for case in CASES
    }
    return rates, [found[name] for name in ASSUMPTIONS]


def read_goals(vault: Path, start: date) -> list[tuple[Decimal, date]]:
    """Return each goal's amount and date."""
    goals = []
    try:
        for read in _rows(vault, GOALS_FILE, "goal,amount_usd,by_date,set_on,note"):
            if read.row["goal"] != "net_worth":
                raise read.stop("goal must be net_worth")
            amount, by = read.number("amount_usd"), read.day("by_date")
            if not start < by <= END:
                raise read.stop("by_date is outside the projection")
            goals.append((amount, by))
    except EstimateStopped as error:
        raise Missing(f"Cannot use {error}") from None
    if not goals:
        raise Missing(f"{GOALS_FILE} has no goal")
    return goals


def _pay_and_spending(vault: Path, snapshot: Snapshot, day: date) -> tuple[Decimal, Decimal, list]:
    """Return a year of take-home pay and of spending, and the rows that explain them."""
    if snapshot.transactions is None:
        raise Missing("The Copilot snapshot has no transactions, so pay and spending are missing")
    after = months_before(day, 12)
    rows = [
        (row, kind)
        for row, kind in classify(snapshot, read_employer(vault).sales)
        if after < row.day <= day
    ]
    since = f"the 12 months to {_day(day)}"
    pay = sorted(
        -row.amount
        for row, kind in rows
        if kind == INCOME and row.amount < 0 and "payroll" in row.name.lower()
    )
    if not pay:
        raise Missing(f"Starting salary is missing: Copilot has no payroll deposit in {since}")
    usual = [amount for amount in pay if amount <= ONE_OFF * pay[(len(pay) - 1) // 2]]
    spent = [row.amount for row, kind in rows if kind == SPENDING]
    taxes = [r.amount for r, kind in rows if kind == SPENDING and _TAX_PAYMENT.search(r.name)]
    spending = sum(spent, ZERO) - sum(taxes, ZERO)
    if spending <= 0:
        raise Missing(f"Starting spending is missing: Copilot has none in {since}")
    other = [row.amount for row, kind in rows if kind == UNCLASSIFIED]
    paid = f"{len(usual)} payroll deposits in {since}, after tax and 401k."
    if left := len(pay) - len(usual):
        paid += (
            f" Left out: {left} more than {ONE_OFF} times the usual size, such as shares paid out"
            " through payroll."
        )
    left_out = f" {len(taxes)} tax payments are left out." if taxes else ""
    explained = [
        _figure("Take-home pay, a year", sum(usual, ZERO), paid),
        _figure("Spending, a year", spending, f"In the same 12 months.{left_out}"),
    ]
    if other:
        explained.append(
            _figure(
                "Unclassified transfers, not counted",
                -sum(other, ZERO),
                f"{len(other)} in the same 12 months. Some may be spending.",
            )
        )
    return sum(usual, ZERO), spending, explained


def _figure(name: str, value: Decimal, detail: str) -> Row:
    return {"name": name, "value": value, "detail": detail}


def _tax_line(vault: Path, year: int, line: str) -> tuple[Decimal, Decimal]:
    """Return a line's federal and California amounts from the year's estimate."""
    file = TAX_FILE.format(year)
    try:
        for read in _rows(vault, file, "line,federal,california,status,source"):
            if read.row["line"] == line:
                return read.number("federal", signed=True), read.number("california", signed=True)
    except EstimateStopped as error:
        raise Missing(f"Cannot use {error}") from None
    raise Missing(f"No line in {file}: {line}")


def _contributions(vault: Path, day: date) -> tuple[Decimal, Row]:
    # Early in a year only the year before has an estimate.
    has_own = (vault / TAX_FILE.format(day.year)).exists()
    year = day.year if has_own else day.year - 1
    amount = -_tax_line(vault, year, CONTRIBUTIONS_LINE)[0]
    if amount < 0:
        raise Missing(f"{TAX_FILE.format(year)}: {CONTRIBUTIONS_LINE} is not a deduction")
    detail = f"From the {year} tax estimate. The same amount every year."
    return amount, _figure("Pre-tax 401k contributions, a year", amount, detail)


def _vests(vault: Path, snapshot: Snapshot, day: date, held: Decimal) -> tuple[Dated, Row]:
    """Return each vest's value after withholding, at the snapshot's price."""
    try:
        planned = [
            (read.day("vest_date"), read.number("shares"), read.is_estimate(), read.text("source"))
            for read in _rows(vault, UNVESTED_FILE, "vest_date,shares,status,source")
        ]
        files = read_files(vault)
        releases = build_tables(files)["employer_release"]
    except EstimateStopped as error:
        raise Missing(f"Cannot use {error}") from None
    except (ImportStopped, OSError):
        raise Missing("Cannot use the employer stock files") from None
    # Copilot keeps the vested shares in an account without a number.
    tickers = {file.ticker for file in files}
    holdings = snapshot.holdings.items()
    counts = [n for (last4, _, symbol), n in holdings if not last4 and symbol in tickers]
    shares = sum(counts, ZERO)
    if len(tickers) != 1 or not shares or not held:
        raise Missing("The Copilot snapshot gives no price for employer stock")
    after = months_before(day, 12).isoformat()
    recent = [r for r in releases if after < r["vest_date"] <= day.isoformat()]
    released = sum((r["shares_released"] for r in recent), ZERO)
    if not released:
        raise Missing("The vault has no vest in the last 12 months to take the withholding from")
    kept = sum((r["shares_kept"] for r in recent), ZERO) / released
    vests = tuple(
        (when, cents(count * kept * held / shares))
        for when, count, _, _ in planned
        if day < when <= END
    )
    detail = (
        f"{len(vests)} vests, at the price of {_day(day)}, less the share withheld for tax in the"
        " last 12 months."
    )
    return vests, _figure("Unvested shares", sum((v for _, v in vests), ZERO), detail)


def _optional(vault: Path, snapshot: Snapshot, day: date, held: Decimal) -> tuple[dict, list, list]:
    """Return what the vault has of the inputs a projection can do without, and what it lacks."""
    inputs: dict = {}
    figures, left_out = [], []
    try:
        inputs["vests"], figure = _vests(vault, snapshot, day, held)
        figures.append(figure)
    except Missing as error:
        left_out.append(f"Unvested shares. {error}.")
    try:
        inputs["contributions"], figure = _contributions(vault, day)
        figures.append(figure)
    except Missing as error:
        left_out.append(f"401k contributions. {error}.")
    taxes = []
    for year in range(day.year, END.year + 1):
        due = date(year, 4, 15)
        if due <= day:
            continue
        try:
            owed = sum(_tax_line(vault, year - 1, BALANCE_LINE), ZERO)
        except Missing as error:
            left_out.append(f"Tax due or refunded in April {year}. {error}.")
            continue
        taxes.append((due, owed))
        detail = f"Federal and California, from the {year - 1} tax estimate. Negative is a refund."
        figures.append(_figure(f"Tax due {_day(due)}", owed, detail))
    inputs["taxes"] = tuple(taxes)
    left_out += [
        "Tax on investment growth and on anything sold.",
        "Employer 401k match and after-tax 401k contributions. The vault has no figure for them.",
    ]
    return inputs, figures, left_out


def _goal(amount: Decimal, by: date, cases: dict[str, dict[date, Point]]) -> Row:
    results = []
    for case, points in cases.items():
        value = points[by].total
        reached = value >= amount
        gap = None if reached else amount - value
        results.append({"case": case, "value": value, "reached": reached, "gap": gap})
    return {"amount": amount, "by": by.isoformat(), "cases": results}


def _lines(point: Point) -> Row:
    return {name: value for name, value in asdict(point).items() if name != "day"}


def projection(vault: Path) -> Row:
    """Return the whole screen."""
    today = net_worth(vault)
    if today["total"] is None:
        return unavailable(f"Starting balances are missing. {today['copilot_problem']}")
    day = date.fromisoformat(str(today["as_of"]))
    body = unavailable(None) | {"as_of": day.isoformat()}
    if day >= END:
        return body | {"problem": f"The projection ends on {_day(END)}"}
    try:
        snapshot = load(vault, day.isoformat())
        pay, spending, figures = _pay_and_spending(vault, snapshot, day)
        rates, assumptions = read_assumptions(vault)
    except Missing as error:
        return body | {"problem": f"{error}"}
    try:
        goals, goal_problem = read_goals(vault, day), None
    except Missing as error:
        goals, goal_problem = [], f"{error}"

    balances = {group["name"]: group["value"] for group in today["groups"]}
    optional, more, left_out = _optional(vault, snapshot, day, balances[EMPLOYER])
    if today["manual_problem"]:
        left_out.insert(0, f"Accounts Copilot does not cover. {today['manual_problem']}.")
    start = Start(
        day=day,
        cash=balances["cash"],
        investments=balances["taxable investments"],
        employer=balances[EMPLOYER],
        retirement=balances["retirement"],
        debt=balances[CARDS],
        pay=pay,
        spending=spending,
        **optional,
    )
    stops = tuple(by for _, by in goals)
    cases = {
        case: {point.day: point for point in project(start, rates[case], END, stops)}
        for case in CASES
    }
    # In December, the end of the same month says nothing new.
    first_year = day.year + (day.month == 12)
    year_ends = [date(year, 12, 31) for year in range(first_year, END.year + 1)]
    return body | {
        "end": END.isoformat(),
        "history": [
            {"day": when.isoformat()} | {case: cases[case][when].total for case in CASES}
            for when in cases["middle"]
        ],
        "goals": [_goal(amount, by, cases) for amount, by in goals],
        "goal_problem": goal_problem,
        "years": [
            {"day": when.isoformat()} | {case: _lines(cases[case][when]) for case in CASES}
            for when in year_ends
        ],
        "assumptions": assumptions,
        "figures": figures + more,
        "left_out": left_out,
    }


def unavailable(problem: str | None) -> Row:
    """Return the screen without any figures, and why."""
    return {
        "sample": False,
        "as_of": None,
        "cadence_s": CADENCE_S,
        "problem": problem,
        "end": END.isoformat(),
        "history": [],
        "goals": [],
        "goal_problem": None,
        "years": [],
        "assumptions": [],
        "figures": [],
        "left_out": [],
    }
