"""What the Taxes tab shows: the estimates already in the vault, copied without any tax math.

It reads these files. Dates are YYYY-MM-DD and amounts are plain decimals.
- `tax/<year>/estimate.csv`: the net capital gain or loss, line by line. A row marked `total` is a
  running total, so it is shown as one and never added to anything.
- `tax/<year>/open_items.csv`: what is unsettled and what settles it.
- `tax/dont_buy_until.csv`: wash-sale windows, across years.
- `library/derived/tax/capital_gains_by_year.csv`: gains by term, with the filed year to compare.
- `library/derived/tax/wash_sales_<year>.csv` and `tax_estimate_<year>.csv`.

A file that is missing or cannot be read leaves its figures out and says so. No other source or
made-up figure takes its place. The date shown is when the file was last saved, because the files
do not carry a date of their own. Payment due dates come from the tax rules.

Step 10.3 replaces these files with calculated results.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from axis.estimate import RULES, EstimateStopped, Reader, read_rows
from axis.mask import mask_text

YEARS = (2026, 2027)
FILED_YEAR = 2025
# The files are updated by hand, on no fixed schedule. The app marks them stale after three weeks.
CADENCE_S = 7 * 86_400
SETTLED = {"closed", "settled"}
TAX_LINES = ("Total tax", "Total payments", "Balance due (+) or refund (-)")

GAINS_FILE = "library/derived/tax/capital_gains_by_year.csv"
DONT_BUY_FILE = "tax/dont_buy_until.csv"
_ISO_DATE = re.compile(r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b")

Row = dict[str, object]


@dataclass
class Source:
    """One vault file: its rows, or why there are none."""

    file: str
    saved: str | None = None
    rows: list[Row] = field(default_factory=list)
    waiting: str | None = None
    problem: str | None = None


def _load(
    vault: Path, file: str, what: str, columns: str, parse: Callable[[Reader], Row]
) -> Source:
    path = vault / file
    try:
        saved = datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat(timespec="seconds")
        rows = [parse(read) for read in read_rows(path, columns.split(","))]
    except FileNotFoundError:
        return Source(file, waiting=f"Waiting for {what}: {file}")
    except EstimateStopped as error:
        return Source(file, problem=f"Cannot use {error}")
    except OSError:
        return Source(file, problem=f"Cannot open {file}")
    return Source(file, saved, rows)


def _texts(read: Reader, *columns: str) -> Row:
    return {column: mask_text(read.row[column]) for column in columns}


def _amounts(read: Reader, *columns: str) -> Row:
    """Read amounts that may be blank. A blank is None, never 0."""
    return {c: read.number(c, signed=True) if read.row[c] else None for c in columns}


def _estimate_row(read: Reader) -> Row:
    if read.row["kind"] not in ("item", "total"):
        raise read.stop("kind must be item or total")
    amount = read.number("amount", signed=True)
    return {**_texts(read, "line", "status", "note"), "kind": read.row["kind"], "amount": amount}


def _gains_row(read: Reader) -> Row:
    if not re.fullmatch(r"[0-9]{4}", read.row["tax_year"]):
        raise read.stop("cannot read tax_year")
    return {
        "year": int(read.row["tax_year"]),
        "filed": read.row["status"].startswith("filed"),
        **_amounts(read, "net_short_term", "net_long_term", "total_net"),
        **_amounts(read, "carryover_in", "carryover_out", "wash_sale_adjustments_st"),
        **_texts(read, "status", "source"),
    }


def _wash_row(read: Reader) -> Row:
    return {
        **_texts(read, "sold_account", "sold_item", "replacement_item", "replacement_account"),
        **_texts(read, "likelihood", "effect", "on_broker_1099", "status"),
        "sale_date": read.day("sale_date").isoformat(),
        "replacement_date": read.day("replacement_date").isoformat(),
        "loss": read.number("loss_before_wash"),
    }


def _dont_buy_row(read: Reader) -> Row:
    return {
        **_texts(read, "ticker", "reason"),
        "loss_date": read.day("loss_date").isoformat(),
        "last_day": read.day("last_day_of_window").isoformat(),
    }


def _tax_row(read: Reader) -> Row:
    return {**_texts(read, "line", "status"), **_amounts(read, "federal", "california")}


def _item_row(read: Reader) -> Row:
    row = _texts(read, "id", "topic", "status", "detail", "settled_by")
    return {**row, "settled": read.row["status"].lower() in SETTLED}


def _section(*sources: Source, missing: list[str] | None = None, **body: object) -> Row:
    return {
        "sources": [{"file": s.file, "saved": s.saved} for s in sources if s.saved],
        "waiting": [s.waiting for s in sources if s.waiting],
        "problems": [s.problem for s in sources if s.problem],
        "missing": missing or [],
        **body,
    }


def _whole(amount: object) -> Decimal | None:
    return amount.quantize(Decimal(1), ROUND_HALF_UP) if isinstance(amount, Decimal) else None


def _gains(source: Source, totals: list[Row], year: int) -> Row:
    """Return the year's rows, each with the running total it splits, and the filed year."""
    rows = []
    for row in source.rows:
        if row["year"] == year:
            same = [t["line"] for t in totals if _whole(t["amount"]) == _whole(row["total_net"])]
            rows.append({**row, "splits": same[0] if same else None})
    rows.sort(key=lambda row: row["splits"] is None)  # another version of the figures comes last
    filed = [row for row in source.rows if row["year"] == FILED_YEAR and row["filed"]]
    missing = []
    if source.saved and not rows:
        missing.append(f"Waiting for a {year} row in {GAINS_FILE}")
    if source.saved and not filed:
        missing.append(f"No filed {FILED_YEAR} row in {GAINS_FILE}")
    if rows:
        split = {row["splits"] for row in rows}
        missing += [
            f"No split by term or carryover for: {t['line']}"
            for t in totals
            if t["line"] not in split
        ]
    return _section(source, missing=missing, rows=rows, filed=filed)


def _key_dates(year: int, items: list[Row], windows: list[Row], today: date) -> list[Row]:
    dates: dict[tuple[str, str], list[str]] = {}
    rules = RULES[year]
    for name, part in (
        ("Federal", rules.federal_penalty),
        ("California", rules.california_penalty),
    ):
        for due, share in part.installments:
            if share:
                dates.setdefault((due.isoformat(), "Estimated tax payment"), []).append(name)
    for item in items:
        for day in _ISO_DATE.findall(str(item["settled_by"])) if not item["settled"] else ():
            dates.setdefault((day, "Open item"), []).append(str(item["topic"]))
    for row in windows:
        if str(year) in (str(row["loss_date"])[:4], str(row["last_day"])[:4]):
            key = (str(row["last_day"]), "Last day of a don't-buy window")
            dates.setdefault(key, []).append(str(row["ticker"]))
    rows = [
        {"date": day, "what": what, "detail": ", ".join(names), "past": day < today.isoformat()}
        for (day, what), names in sorted(dates.items())
    ]
    return sorted(rows, key=lambda row: bool(row["past"]))  # what is still ahead comes first


def _year(vault: Path, year: int, gains: Source, dont_buy: Source, today: date) -> Row:
    derived = "library/derived/tax"
    estimate = _load(
        vault,
        f"tax/{year}/estimate.csv",
        f"the first {year} capital gains estimate",
        "line,kind,amount,status,note",
        _estimate_row,
    )
    tax = _load(
        vault,
        f"{derived}/tax_estimate_{year}.csv",
        f"the first {year} full tax estimate",
        "line,federal,california,status,source",
        _tax_row,
    )
    wash = _load(
        vault,
        f"{derived}/wash_sales_{year}.csv",
        f"the first {year} wash-sale check",
        "sold_account,sold_item,sale_date,loss_before_wash,replacement_item,replacement_account,"
        "replacement_date,likelihood,effect,on_broker_1099,status,source",
        _wash_row,
    )
    items = _load(
        vault,
        f"tax/{year}/open_items.csv",
        f"the {year} list of open items",
        "id,topic,status,detail,settled_by",
        _item_row,
    )
    totals = [row for row in estimate.rows if row["kind"] == "total"]
    windows = [{**row, "ended": str(row["last_day"]) < today.isoformat()} for row in dont_buy.rows]
    tax_lines = [row for name in TAX_LINES for row in tax.rows if row["line"] == name]
    found = {row["line"] for row in tax_lines}
    missing = [f"No line in {tax.file}: {n}" for n in TAX_LINES if tax.saved and n not in found]
    if estimate.saved and not totals:
        missing.append(f"No running total in {estimate.file}")
    return {
        "year": year,
        "summary": _section(estimate, tax, missing=missing, totals=totals, tax=tax_lines),
        "gains": _gains(gains, totals, year),
        "lines": _section(estimate, rows=estimate.rows),
        "wash_sales": _section(wash, rows=wash.rows),
        "dont_buy": _section(dont_buy, rows=windows),
        "tax": _section(tax, rows=tax.rows),
        "open_items": _section(items, rows=sorted(items.rows, key=lambda r: bool(r["settled"]))),
        "key_dates": _section(
            items, dont_buy, rows=_key_dates(year, items.rows, dont_buy.rows, today)
        ),
    }


def _oldest(years: list[Row]) -> str | None:
    saved = [
        source["saved"]
        for year in years
        for section in year.values()
        if isinstance(section, dict)
        for source in section["sources"]
    ]
    return min(saved, default=None)


def taxes(vault: Path, today: date) -> Row:
    """Return the whole tab. `today` only decides which dates have passed."""
    gains = _load(
        vault,
        GAINS_FILE,
        "the gains by term",
        "tax_year,net_short_term,net_long_term,total_net,carryover_in,carryover_out,"
        "wash_sale_adjustments_st,status,source",
        _gains_row,
    )
    dont_buy = _load(
        vault,
        DONT_BUY_FILE,
        "the don't-buy-until list",
        "ticker,loss_date,last_day_of_window,reason",
        _dont_buy_row,
    )
    years = [_year(vault, year, gains, dont_buy, today) for year in YEARS]
    started = [y["year"] for y in years if y["lines"]["rows"] or y["tax"]["rows"]]
    return {
        "sample": False,
        "as_of": _oldest(years),
        "cadence_s": CADENCE_S,
        "problem": None,
        "open_year": started[-1] if started else YEARS[0],
        "years": years,
    }


def unavailable(problem: str) -> Row:
    """Return the tab without any figures, and why."""
    return {
        "sample": False,
        "as_of": None,
        "cadence_s": CADENCE_S,
        "problem": problem,
        "open_year": YEARS[0],
        "years": [],
    }
