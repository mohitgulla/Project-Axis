"""Calculate one year's tax estimate from the vault and save it there.

    uv run python -m axis.estimate 2026

It reads three files in `tax/<year>/`. Amounts are plain decimals. `status` is `actual` or
`ESTIMATE`, and `source` says where the figure came from.

`payslips.csv`: one row per payslip, oldest first, with the year-to-date figures printed on it.
The last row is used. To estimate a full year early, add an `ESTIMATE` row for the last payslip.
- `pay_date`: YYYY-MM-DD
- `gross_ytd`: all taxable pay, with bonus and vested shares
- `pretax_401k_ytd`: traditional 401k only, not Roth or after-tax
- `pretax_benefits_ytd`: medical, dental and vision. Not HSA, which California taxes.
- `federal_withheld_ytd`, `medicare_withheld_ytd`, `california_withheld_ytd`, `sdi_withheld_ytd`
- `status`, `source`

`estimate_inputs.csv`: `name,date,amount,status,source`. Every name in `INPUT_NAMES` once, with
0 when there is none. A figure from last year's return can have the status `MISSING` and no
amount. `federal_payment` and `california_payment` are for estimated tax payments: any number of
rows, and the only ones with a date.

`estimate_questions.csv`: `question,name,change,source`. An open question and how much an input
changes if it is answered the other way. Rows with the same question apply together.

It writes `tax_estimate.csv` and `tax_payments.csv` to `reports/<year>/`, with one scenario as
entered and one per question. Errors and the summary never show an amount.
"""

import csv
import io
import re
import sys
from dataclasses import dataclass, fields, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from axis.tax import rules_2026, rules_2027
from axis.tax.estimate import ZERO, Estimate, Inputs, cents, estimate
from axis.tax.rules import YearRules
from axis.vault import VaultError, open_vault

RULES = {module.RULES.year: module.RULES for module in (rules_2026, rules_2027)}
AS_ENTERED = "as entered"

# payslip column: input
PAY_COLUMNS = {
    "gross_ytd": "gross_pay",
    "pretax_401k_ytd": "pretax_401k",
    "pretax_benefits_ytd": "pretax_benefits",
    "federal_withheld_ytd": "federal_withheld",
    "medicare_withheld_ytd": "medicare_withheld",
    "california_withheld_ytd": "california_withheld",
    "sdi_withheld_ytd": "sdi_withheld",
}
PAYSLIP_COLUMNS = ["pay_date", *PAY_COLUMNS, "status", "source"]
PAYMENTS = {"federal_payment": "federal_payments", "california_payment": "california_payments"}
PRIOR_YEAR = {field.name for field in fields(Inputs) if field.name.startswith("prior_")}
INPUT_NAMES = [
    field.name
    for field in fields(Inputs)
    if field.name not in {*PAY_COLUMNS.values(), *PAYMENTS.values()}
]
SIGNED = {"short_term_gain", "long_term_gain", "other_income"}
CHANGEABLE = [name for name in INPUT_NAMES if name not in PRIOR_YEAR]

TOLERANCE = Decimal(1)  # the rounding of a year of payslips
_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]{1,2})?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


class EstimateStopped(RuntimeError):
    """A file cannot be used. The message holds no value from it."""


@dataclass(frozen=True)
class Reader:
    """Read the cells of one row. An error names the row and column, never the value."""

    where: str
    row: dict[str, str]

    def stop(self, problem: str) -> EstimateStopped:
        return EstimateStopped(f"{self.where}: {problem}")

    def text(self, column: str) -> str:
        if not self.row[column]:
            raise self.stop(f"{column} is blank")
        return self.row[column]

    def number(self, column: str, signed: bool = False) -> Decimal:
        text = self.row[column]
        if not _NUMBER.fullmatch(text):
            raise self.stop(f"cannot read {column}")
        if text.startswith("-") and not signed:
            raise self.stop(f"{column} is negative")
        return Decimal(text)

    def day(self, column: str) -> date:
        try:
            if not _DATE.fullmatch(self.row[column]):
                raise ValueError
            return date.fromisoformat(self.row[column])
        except ValueError:
            raise self.stop(f"cannot read {column}") from None

    def is_estimate(self) -> bool:
        if self.row["status"] not in ("actual", "ESTIMATE"):
            raise self.stop("status must be actual or ESTIMATE")
        return self.row["status"] == "ESTIMATE"


def read_rows(path: Path, columns: list[str]) -> list[Reader]:
    """Return the rows of a CSV that has exactly these columns, or stop."""
    try:
        text = path.read_bytes().decode("utf-8-sig")
        lines = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except FileNotFoundError:
        raise EstimateStopped(f"{path.name}: not found") from None
    except (UnicodeDecodeError, csv.Error):
        raise EstimateStopped(f"{path.name}: not a readable CSV") from None
    if not lines or lines[0] != columns:
        raise EstimateStopped(f"{path.name}: the columns must be {','.join(columns)}")
    rows = []
    for number, cells in enumerate(lines[1:], 1):
        if len(cells) != len(columns):
            raise EstimateStopped(f"{path.name} row {number}: expected {len(columns)} columns")
        values = dict(zip(columns, (cell.strip() for cell in cells), strict=True))
        rows.append(Reader(f"{path.name} row {number}", values))
    return rows


@dataclass(frozen=True)
class Payslip:
    pay_date: date
    is_estimate: bool
    amounts: dict[str, Decimal]  # by input name


def read_payslips(path: Path, rules: YearRules) -> list[Payslip]:
    """Read the payslips, and stop at a row that cannot be right."""
    slips: list[Payslip] = []
    for read in read_rows(path, PAYSLIP_COLUMNS):
        slip = Payslip(
            read.day("pay_date"),
            read.is_estimate(),
            {name: read.number(column) for column, name in PAY_COLUMNS.items()},
        )
        read.text("source")
        if slip.pay_date.year != rules.year:
            raise read.stop("pay_date is not in the tax year")
        if slips:
            before = slips[-1]
            if slip.pay_date <= before.pay_date:
                raise read.stop("pay_date is not after the row above")
            if before.is_estimate and not slip.is_estimate:
                raise read.stop("an actual row is below an ESTIMATE row; remove the estimate")
            for column, name in PAY_COLUMNS.items():
                if slip.amounts[name] < before.amounts[name]:
                    raise read.stop(f"{column} is lower than in the row above")
        _check_amounts(read, slip.amounts, rules)
        slips.append(slip)
    if not slips:
        raise EstimateStopped(f"{path.name}: no rows")
    return slips


def _check_amounts(read: Reader, amounts: dict[str, Decimal], rules: YearRules) -> None:
    gross = amounts["gross_pay"]
    if sum(amounts.values()) - gross > gross:
        raise read.stop("the deductions and withholding are more than gross_ytd")
    # Medicare has no wage limit, so it can be worked out from the pay on the same row.
    wages = gross - amounts["pretax_benefits"]
    extra = max(wages - rules.additional_medicare_threshold, ZERO)
    medicare = rules.medicare_rate * wages + rules.additional_medicare_rate * extra
    if abs(amounts["medicare_withheld"] - medicare) > TOLERANCE:
        raise read.stop("medicare_withheld_ytd does not fit gross_ytd less pretax_benefits_ytd")
    if amounts["sdi_withheld"] > rules.sdi_rate * gross + TOLERANCE:
        raise read.stop("sdi_withheld_ytd is more than the SDI rate allows")


def read_inputs(path: Path, rules: YearRules) -> tuple[dict, list[str]]:
    """Return the inputs by name, and the names whose amount is missing."""
    values: dict = {}
    payments: dict[str, list[tuple[date, Decimal]]] = {name: [] for name in PAYMENTS.values()}
    missing = []
    last_due = rules.federal_penalty.installments[-1][0]
    for read in read_rows(path, ["name", "date", "amount", "status", "source"]):
        name = read.text("name")
        read.text("source")
        if name in PAYMENTS:
            read.is_estimate()
            day = read.day("date")
            if not date(rules.year, 1, 1) <= day <= last_due:
                raise read.stop("date is outside the year's payment dates")
            payments[PAYMENTS[name]].append((day, read.number("amount")))
            continue
        if name not in INPUT_NAMES:
            raise read.stop("name is not a known input")
        if name in values:
            raise read.stop(f"{name} is there twice")
        if read.row["date"]:
            raise read.stop("only payments have a date")
        if name in PRIOR_YEAR and read.row["status"] == "MISSING":
            if read.row["amount"]:
                raise read.stop("a MISSING row has an amount")
            values[name] = None
            missing.append(name)
            continue
        read.is_estimate()
        values[name] = read.number("amount", signed=name in SIGNED)
    absent = [name for name in INPUT_NAMES if name not in values]
    if absent:
        raise EstimateStopped(f"{path.name}: no row for {', '.join(absent)}")
    if values["qualified_dividends"] > values["ordinary_dividends"]:
        raise EstimateStopped(f"{path.name}: qualified_dividends is more than ordinary_dividends")
    return values | {name: tuple(sorted(rows)) for name, rows in payments.items()}, missing


def read_scenarios(path: Path, base: Inputs) -> dict[str, Inputs]:
    """Return the inputs as entered, then once per question with its changes applied."""
    scenarios = {AS_ENTERED: base}
    for read in read_rows(path, ["question", "name", "change", "source"]):
        question, name = read.text("question"), read.text("name")
        read.text("source")
        if question == AS_ENTERED:
            raise read.stop("question needs another name")
        if name not in CHANGEABLE:
            raise read.stop("name is not an input that can change")
        inputs = scenarios.get(question, base)
        value = getattr(inputs, name) + read.number("change", signed=True)
        if value < 0 and name not in SIGNED:
            raise read.stop(f"the change makes {name} negative")
        scenarios[question] = replace(inputs, **{name: value})
    for inputs in scenarios.values():
        if inputs.qualified_dividends > inputs.ordinary_dividends:
            raise EstimateStopped(
                f"{path.name}: a question makes qualified_dividends more than ordinary_dividends"
            )
    return scenarios


def _lines(inputs: Inputs, result: Estimate) -> list[tuple[str, Decimal | None, Decimal | None]]:
    """List the report lines as (line, federal, California)."""
    federal, california, capital = result.federal, result.california, result.capital

    def both(line, value):
        return line, value, value

    def each(line, read):
        return line, read(federal), read(california) if california else None

    return [
        both("gross_pay", inputs.gross_pay),
        both("pretax_401k", -inputs.pretax_401k),
        both("pretax_benefits", -inputs.pretax_benefits),
        both("wages", result.wages),
        both("interest", inputs.interest),
        both("ordinary_dividends", inputs.ordinary_dividends),
        both("capital_gain_or_allowed_loss", capital.in_income),
        both("other_income", inputs.other_income),
        both("agi", federal.agi),
        each("deduction", lambda part: part.deduction),
        each("taxable_income", lambda part: part.taxable_income),
        ("exemption_credit", None, california.exemption_credit if california else None),
        each("income_tax", lambda part: part.income_tax),
        ("additional_medicare_tax", federal.additional_medicare, None),
        ("net_investment_income_tax", federal.investment_tax, None),
        ("surcharge_over_1_million", None, california.surcharge if california else None),
        each("total_tax", lambda part: part.total_tax),
        each("withheld", lambda part: part.withheld),
        each("estimated_payments", lambda part: part.paid),
        each("balance_due", lambda part: part.balance),
        each("penalty_test_current_year", lambda part: part.penalty.current_year_test),
        each("penalty_test_prior_year", lambda part: part.penalty.prior_year_test),
        each("payments_needed_to_avoid_penalty", lambda part: part.penalty.required),
        each("still_to_pay_to_avoid_penalty", lambda part: part.penalty.still_to_pay),
        both("net_capital_gain_or_loss", capital.net),
        both("short_term_carryover_out", capital.short_term_carryover),
        both("long_term_carryover_out", capital.long_term_carryover),
    ]


def _write(path: Path, rows: list[list]) -> None:
    text = io.StringIO()
    csv.writer(text, lineterminator="\n").writerows(
        [f"{cents(cell):f}" if isinstance(cell, Decimal) else cell for cell in row] for row in rows
    )
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text(text.getvalue(), "utf-8")


def run(vault: Path, year: int) -> list[str]:
    """Calculate every scenario, write both reports and return a summary without amounts."""
    if year not in RULES:
        raise EstimateStopped(f"no tax rules for {year}")
    rules = RULES[year]
    folder = vault / "tax" / str(year)
    slips = read_payslips(folder / "payslips.csv", rules)
    values, unknown = read_inputs(folder / "estimate_inputs.csv", rules)
    base = Inputs(**slips[-1].amounts, **values)
    scenarios = read_scenarios(folder / "estimate_questions.csv", base)

    lines = [["scenario", "line", "federal", "california", "status"]]
    payments = [
        ["scenario", "return", "due_date", "required", "withheld", "paid", "short", "status"]
    ]
    for scenario, inputs in scenarios.items():
        result = estimate(inputs, rules)
        lines += [[scenario, *line, "ESTIMATE"] for line in _lines(inputs, result)]
        for name, part in (("federal", result.federal), ("california", result.california)):
            for row in part.penalty.installments if part else ():
                amounts = (row.required, row.withheld, row.paid, row.short)
                payments.append([scenario, name, row.due.isoformat(), *amounts, "ESTIMATE"])

    reports = vault / "reports" / str(year)
    reports.mkdir(mode=0o700, parents=True, exist_ok=True)
    _write(reports / "tax_estimate.csv", lines)
    _write(reports / "tax_payments.csv", payments)

    last = slips[-1]
    summary = [
        f"{year} estimate saved: {len(scenarios) - 1} open questions, each shown both ways",
        f"payslips: {len(slips)}, the last {last.pay_date}"
        f" ({'ESTIMATE' if last.is_estimate else 'actual'})",
    ]
    if last.pay_date.month < 12:
        summary.append("PARTIAL YEAR: pay and withholding stop at the last payslip")
    if rules.missing:
        summary.append(f"California not calculated, not published: {', '.join(rules.missing)}")
    summary += [f"missing: {name}" for name in unknown]
    return summary


def main(arguments: list[str]) -> int:
    if len(arguments) != 1 or not re.fullmatch(r"[0-9]{4}", arguments[0]):
        print("usage: python -m axis.estimate <year>", file=sys.stderr)
        return 2
    try:
        print("\n".join(run(open_vault(), int(arguments[0]))))
    except (EstimateStopped, VaultError) as error:
        print(f"Estimate stopped, reports unchanged. {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
