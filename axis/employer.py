"""Load employer stock vests, lots and sales from the vault into the database.

    uv run python -m axis.employer

The files are `library/derived/<ticker>/<ticker>_<kind>.csv`, extracted from the plan reports.
Tables:
- `employer_release`: each vested award: shares released, sold for tax and kept.
- `employer_lot`: each lot the plan listed as held on `as_of`.
- `employer_vest`: one acquisition per vest date. Use this one to count acquisitions, because
  the same shares are also in the two tables above.
- `employer_sale`: sales the owner made. Shares sold for tax are not here.
- `employer_next_vest`: the next vest date, when a file gives it.

In a lot, `basis` is shares times the vest price and `plan_wash_adjustment` is what the plan
added for wash sales. Do not add it a second time. A sale's `plan_basis` is the plan's own
total, so it can already include such adjustments.

`label` is `actual` or `estimate`. The tables are rebuilt from the files on every run. Errors
and the summary never show a ticker, share count or amount.
"""

import csv
import hashlib
import io
import re
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

from axis.activity import mask_long_numbers
from axis.db import ImportStopped, transaction
from axis.vault import VaultError, open_vault

COLUMNS = {
    "rsu_releases": "release_date settlement_date units_released units_sold release_price"
    " sale_price gain_loss_on_sold source",
    "rsu_lots": "acquisition_date adjusted_acquisition_date lot term adjusted_cost_basis"
    " adjusted_cost_per_share shares wash_adjusted source",
    "sales": "trade_date settlement_date shares price proceeds cost_basis gain_loss term"
    " status source",
    "next_vest": "vest_date status source",
}
_FILE_NAME = re.compile(
    r"(?P<ticker>[a-z.]+)_(?:(?P<kind>rsu_releases|sales)_(?P<year>[0-9]{4})"
    r"|(?P<lots>rsu_lots)_(?P<as_of>[0-9]{4}-[0-9]{2}-[0-9]{2})|(?P<next>next_vest))\.csv"
)
_NUMBER = re.compile(r"-?[0-9]+(\.[0-9]+)?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TERM = re.compile(r"(long|short)( \(inferred\))?")
CENT = Decimal("0.01")
HALF_CENT = Decimal("0.005")  # the rounding in a price per share

_ROW = """id INTEGER PRIMARY KEY,
        file_id INTEGER NOT NULL REFERENCES employer_file (id),
        row_number INTEGER NOT NULL,
        ticker TEXT NOT NULL,
        label TEXT NOT NULL CHECK (label IN ('actual', 'estimate')),
        status TEXT NOT NULL,
        source TEXT NOT NULL,"""

# Parents first. Rows are written in this order and cleared in the reverse order.
SCHEMA = {
    "employer_file": """
        id INTEGER PRIMARY KEY,
        sha256 TEXT NOT NULL,
        path TEXT NOT NULL UNIQUE""",
    "employer_release": f"""{_ROW}
        vest_date TEXT NOT NULL,
        settlement_date TEXT,
        shares_released TEXT NOT NULL,
        shares_for_tax TEXT NOT NULL,
        shares_kept TEXT NOT NULL,
        basis_per_share TEXT NOT NULL,
        tax_sale_price TEXT,
        tax_sale_proceeds TEXT NOT NULL,
        tax_sale_basis TEXT NOT NULL,
        tax_sale_gain TEXT NOT NULL""",
    "employer_lot": f"""{_ROW}
        as_of TEXT NOT NULL,
        vest_date TEXT NOT NULL,
        lot TEXT NOT NULL,
        term TEXT NOT NULL,
        shares TEXT NOT NULL,
        basis_per_share TEXT,
        basis TEXT,
        plan_wash_adjustment TEXT,
        plan_adjusted_basis TEXT NOT NULL,
        plan_adjusted_date TEXT""",
    "employer_sale": f"""{_ROW}
        trade_date TEXT NOT NULL,
        settlement_date TEXT,
        shares TEXT NOT NULL,
        price TEXT,
        proceeds TEXT NOT NULL,
        plan_basis TEXT NOT NULL,
        plan_gain TEXT NOT NULL,
        term TEXT NOT NULL,
        term_inferred INTEGER NOT NULL""",
    "employer_next_vest": f"""{_ROW}
        vest_date TEXT NOT NULL""",
    "employer_vest": """
        id INTEGER PRIMARY KEY,
        ticker TEXT NOT NULL,
        vest_date TEXT NOT NULL,
        basis_per_share TEXT,
        shares_released TEXT,
        shares_for_tax TEXT,
        shares_kept TEXT,
        shares_held TEXT,
        label TEXT NOT NULL CHECK (label IN ('actual', 'estimate')),
        UNIQUE (ticker, vest_date)""",
}


@dataclass(frozen=True)
class PlanFile:
    ticker: str
    kind: str
    period: str  # the year or statement date in the file name
    path: str
    sha256: str
    rows: list[dict[str, str]]

    @property
    def name(self) -> str:
        """Name the file without its ticker."""
        return f"{self.kind} {self.period}".strip()


class Reader:
    """Read the cells of one row. An error names the column, never the value."""

    def __init__(self, file: PlanFile, number: int):
        self.row = file.rows[number - 1]
        self.where = f"{file.name} row {number}"

    def stop(self, problem: str) -> ImportStopped:
        return ImportStopped(f"{self.where}: {problem}")

    def text(self, column: str) -> str:
        text = mask_long_numbers(self.row[column].strip())
        if not text:
            raise self.stop(f"{column} is blank")
        return text

    def number(self, column: str, signed: bool = False) -> Decimal:
        text = self.row[column].strip()
        if not _NUMBER.fullmatch(text) or (text.startswith("-") and not signed):
            raise self.stop(f"cannot read {column}")
        return Decimal(text)

    def day(self, column: str) -> str:
        text = self.row[column].strip()
        try:
            if not _DATE.fullmatch(text):
                raise ValueError
            return date.fromisoformat(text).isoformat()
        except ValueError:
            raise self.stop(f"cannot read {column}") from None

    def optional(self, column: str, read):
        return read(column) if self.row[column].strip() else None

    def term(self) -> tuple[str, bool]:
        match = _TERM.fullmatch(self.row["term"].strip())
        if not match:
            raise self.stop("cannot read term")
        return match[1], bool(match[2])

    def origin(self) -> tuple[str, str, str]:
        """Return label, status and source. A file without a status column is all actual."""
        source = self.text("source")
        status = self.text("status") if "status" in self.row else ""
        if "estimate" in f"{status} {source}".lower():
            return "estimate", status, source
        if status and not status.lower().startswith(("reported", "actual")):
            raise self.stop("status must start with reported, actual or ESTIMATE")
        return "actual", status, source


def _text(value: Decimal) -> str:
    text = f"{value:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _parse_file(path: Path, library: Path) -> PlanFile | None:
    match = _FILE_NAME.fullmatch(path.name)
    if not match or match["ticker"] != path.parent.name:
        return None
    kind = match["kind"] or match["lots"] or match["next"]
    period = match["year"] or match["as_of"] or ""
    where = f"{kind} {period}".strip()
    data = path.read_bytes()
    try:
        if match["as_of"]:
            date.fromisoformat(period)
        text = data.decode("utf-8-sig")
        header, *rows = csv.reader(io.StringIO(text, newline=""), strict=True)
    except (ValueError, csv.Error):
        raise ImportStopped(f"{where}: not a readable CSV") from None
    expected = COLUMNS[kind].split()
    if header != expected and ("status" in expected or header != [*expected, "status"]):
        raise ImportStopped(f"{where}: the columns are not the expected ones")
    if not rows:
        raise ImportStopped(f"{where}: no rows")
    for number, row in enumerate(rows, 1):
        if len(row) != len(header):
            raise ImportStopped(f"{where} row {number}: expected {len(header)} columns")
    return PlanFile(
        ticker=match["ticker"].upper(),
        kind=kind,
        period=period,
        path=path.relative_to(library).as_posix(),
        sha256=hashlib.sha256(data).hexdigest(),
        rows=[dict(zip(header, row, strict=True)) for row in rows],
    )


def read_files(vault: Path) -> list[PlanFile]:
    """Read every plan file. A CSV with another name next to them stops the import."""
    library = vault / "library"
    folders: dict[Path, list[PlanFile | None]] = defaultdict(list)
    for path in sorted((library / "derived").glob("*/*.csv")):
        folders[path.parent].append(_parse_file(path, library))
    plans = [files for files in folders.values() if any(files)]
    if not plans:
        raise ImportStopped("no employer stock files found")
    if not all(all(files) for files in plans):
        raise ImportStopped("a CSV in the employer stock folder has an unexpected name")
    return [file for files in plans for file in files if file]


def _release(read: Reader, file: PlanFile) -> dict:
    released, sold = read.number("units_released"), read.number("units_sold")
    price = read.number("release_price")
    sale_price = read.optional("sale_price", read.number)
    gain = read.number("gain_loss_on_sold", signed=True) if sold else Decimal(0)
    if not released or sold > released:
        raise read.stop("units_sold does not fit units_released")
    if sold and sale_price is None:
        raise read.stop("sale_price is blank")
    if sold and abs(gain - sold * (sale_price - price)) > sold * HALF_CENT + CENT:
        raise read.stop("gain_loss_on_sold does not fit the prices")
    vest_date = read.day("release_date")
    if vest_date[:4] != file.period:
        raise read.stop("release_date is not in the file's year")
    return {
        "vest_date": vest_date,
        "settlement_date": read.optional("settlement_date", read.day),
        "shares_released": released,
        "shares_for_tax": sold,
        "shares_kept": released - sold,
        "basis_per_share": price,
        "tax_sale_price": sale_price,
        # The report rounds the sale price, so its gain gives the closer proceeds.
        "tax_sale_proceeds": sold * price + gain,
        "tax_sale_basis": sold * price,
        "tax_sale_gain": gain,
    }


def _lot(read: Reader, file: PlanFile) -> dict:
    shares, total = read.number("shares"), read.number("adjusted_cost_basis")
    per_share = read.number("adjusted_cost_per_share")
    flag = read.row["wash_adjusted"].strip()
    vest_date = read.day("acquisition_date")
    adjusted_date = read.optional("adjusted_acquisition_date", read.day)
    if not shares or abs(total - shares * per_share) > shares * HALF_CENT + CENT:
        raise read.stop("shares and cost do not fit")
    if flag not in ("", "yes") or bool(flag) != bool(adjusted_date):
        raise read.stop("wash_adjusted does not fit adjusted_acquisition_date")
    if vest_date > file.period:
        raise read.stop("acquisition_date is after the statement")
    return {
        "as_of": file.period,
        "vest_date": vest_date,
        "lot": read.text("lot"),
        "term": read.term()[0],
        "shares": shares,
        # `_split_adjustments` fills these three for an adjusted lot.
        "basis_per_share": None if flag else per_share,
        "basis": None if flag else total,
        "plan_wash_adjustment": None if flag else Decimal(0),
        "plan_adjusted_basis": total,
        "plan_adjusted_date": adjusted_date,
    }


def _sale(read: Reader, file: PlanFile) -> dict:
    shares, price = read.number("shares"), read.optional("price", read.number)
    proceeds, basis = read.number("proceeds"), read.number("cost_basis")
    gain = read.number("gain_loss", signed=True)
    if not shares or proceeds - basis != gain:
        raise read.stop("gain_loss is not proceeds less cost_basis")
    if price is not None and abs(proceeds - shares * price) > shares * HALF_CENT + CENT:
        raise read.stop("proceeds do not fit shares and price")
    trade_date = read.day("trade_date")
    if trade_date[:4] != file.period:
        raise read.stop("trade_date is not in the file's year")
    term, inferred = read.term()
    return {
        "trade_date": trade_date,
        "settlement_date": read.optional("settlement_date", read.day),
        "shares": shares,
        "price": price,
        "proceeds": proceeds,
        "plan_basis": basis,
        "plan_gain": gain,
        "term": term,
        "term_inferred": int(inferred),
    }


def _next_vest(read: Reader, file: PlanFile) -> dict:
    return {"vest_date": read.day("vest_date")}


TABLES = {
    "rsu_releases": ("employer_release", _release),
    "rsu_lots": ("employer_lot", _lot),
    "sales": ("employer_sale", _sale),
    "next_vest": ("employer_next_vest", _next_vest),
}


def _vest_prices(tables: dict[str, list[dict]]) -> dict[tuple[str, str], Decimal]:
    """Return the price of each vest date, from its releases and its unadjusted lots."""
    prices: dict[tuple[str, str], Decimal] = {}
    for row in tables["employer_release"] + tables["employer_lot"]:
        price = row["basis_per_share"]
        if price is None:
            continue
        if prices.setdefault((row["ticker"], row["vest_date"]), price) != price:
            raise ImportStopped(f"vest {row['vest_date']}: the files give two prices")
    return prices


def _split_adjustments(lots: list[dict], prices: dict[tuple[str, str], Decimal]) -> None:
    """Split each adjusted lot into its vest-date basis and the plan's wash-sale addition."""
    for lot in lots:
        price = prices.get((lot["ticker"], lot["vest_date"]))
        if lot["basis"] is not None or price is None:
            continue
        lot["basis_per_share"] = price
        lot["basis"] = lot["shares"] * price
        lot["plan_wash_adjustment"] = lot["plan_adjusted_basis"] - lot["basis"]
        if lot["plan_wash_adjustment"] < 0:
            raise ImportStopped(
                f"vest {lot['vest_date']}: an adjusted lot costs less than its vest price"
            )


def _total(rows: list[dict], column: str) -> Decimal | None:
    return sum((row[column] for row in rows), Decimal(0)) if rows else None


def _vests(tables: dict[str, list[dict]], prices: dict[tuple[str, str], Decimal]) -> list[dict]:
    """Return one acquisition per vest date. A count is None when no file gives it."""
    latest: dict[str, str] = {}
    releases, lots = defaultdict(list), defaultdict(list)
    for row in tables["employer_release"]:
        releases[row["ticker"], row["vest_date"]].append(row)
    for row in tables["employer_lot"]:
        lots[row["ticker"], row["vest_date"]].append(row)
        latest[row["ticker"]] = max(row["as_of"], latest.get(row["ticker"], ""))

    vests = []
    for key in sorted(releases.keys() | lots.keys()):
        ticker, vest_date = key
        as_of = latest.get(ticker, "")
        held = None
        if vest_date <= as_of:
            held = _total([lot for lot in lots[key] if lot["as_of"] == as_of], "shares")
            held = held or Decimal(0)
        labels = {row["label"] for row in releases[key] + lots[key]}
        vests.append(
            {
                "ticker": ticker,
                "vest_date": vest_date,
                "basis_per_share": prices.get(key),
                "shares_released": _total(releases[key], "shares_released"),
                "shares_for_tax": _total(releases[key], "shares_for_tax"),
                "shares_kept": _total(releases[key], "shares_kept"),
                "shares_held": held,
                "label": "estimate" if "estimate" in labels else "actual",
            }
        )
    return vests


def build_tables(files: list[PlanFile]) -> dict[str, list[dict]]:
    """Turn the files into table rows, all checked."""
    tables: dict[str, list[dict]] = {table: [] for table in SCHEMA}
    for file_id, file in enumerate(files, 1):
        tables["employer_file"].append({"sha256": file.sha256, "path": file.path})
        table, parse = TABLES[file.kind]
        for number in range(1, len(file.rows) + 1):
            read = Reader(file, number)
            label, status, source = read.origin()
            tables[table].append(
                {
                    "file_id": file_id,
                    "row_number": number,
                    "ticker": file.ticker,
                    "label": label,
                    "status": status,
                    "source": source,
                    **parse(read, file),
                }
            )
    prices = _vest_prices(tables)
    _split_adjustments(tables["employer_lot"], prices)
    tables["employer_vest"] = _vests(tables, prices)
    return tables


def _write(conn: sqlite3.Connection, tables: dict[str, list[dict]]) -> None:
    """Replace the tables, but leave the database untouched when nothing changed."""
    new = {}
    same = True
    for table, columns in SCHEMA.items():
        conn.execute(f"CREATE TABLE IF NOT EXISTS {table} ({columns}) STRICT")
        new[table] = [
            (number, *(_text(v) if isinstance(v, Decimal) else v for v in row.values()))
            for number, row in enumerate(tables[table], 1)
        ]
        same &= conn.execute(f"SELECT * FROM {table} ORDER BY id").fetchall() == new[table]
    if same:
        return
    for table in reversed(SCHEMA):
        conn.execute(f"DELETE FROM {table}")
    for table, rows in new.items():
        if rows:
            names = ", ".join(["id", *tables[table][0]])
            marks = ", ".join("?" * len(rows[0]))
            conn.executemany(f"INSERT INTO {table} ({names}) VALUES ({marks})", rows)


def _open_items(tables: dict[str, list[dict]], ticker: str) -> list[str]:
    """List what the files do not settle for one plan."""
    vests, lots, sales, upcoming = (
        [row for row in tables[f"employer_{name}"] if row["ticker"] == ticker]
        for name in ("vest", "lot", "sale", "next_vest")
    )
    items = []
    for vest in vests:
        day, kept, held = vest["vest_date"], vest["shares_kept"], vest["shares_held"]
        if kept is not None and held is not None and kept != held:
            items.append(f"vest {day}: shares kept and shares held differ")
        if vest["basis_per_share"] is None:
            items.append(f"vest {day}: no vest price, so the plan's adjustment is not split out")
    if not lots:
        items.append("no lots file")
    years = {int(vest["vest_date"][:4]) for vest in vests}
    if years:
        missing = sorted(set(range(min(years), max(years))) - years)
        items += [f"vests {year}: in no file" for year in missing]
    unreleased = sum(vest["shares_released"] is None for vest in vests)
    if unreleased:
        items.append(
            f"{unreleased} vest dates have no release row, so only the shares still held are known"
        )
    as_of = max((lot["as_of"] for lot in lots), default="")
    for sale in sales:
        day = sale["trade_date"]
        older = ", and the lots file is from before it" if lots and day > as_of else ""
        items.append(f"sale {day}: no file says which lots were sold{older}")
        if sale["label"] == "estimate":
            items.append(f"sale {day}: estimate, waiting for the plan report")
        if sale["term_inferred"]:
            items.append(f"sale {day}: the term is inferred")
    last_vest = max((vest["vest_date"] for vest in vests), default="")
    future = [row for row in upcoming if row["vest_date"] > last_vest]
    if not future:
        items.append("next vest date: not in any file, and it can fall inside a loss window")
    items += [
        f"next vest {row['vest_date']}: estimate" for row in future if row["label"] == "estimate"
    ]
    return items


def _summary(files: list[PlanFile], tables: dict[str, list[dict]]) -> list[str]:
    lines = []
    for file_id, file in enumerate(files, 1):
        rows = [row for row in tables[TABLES[file.kind][0]] if row["file_id"] == file_id]
        estimates = sum(row["label"] == "estimate" for row in rows)
        actual = len(rows) - estimates
        lines.append(f"{file.name}: {len(rows)} rows, {actual} actual, {estimates} estimate")
    vests = tables["employer_vest"]
    both = [v for v in vests if v["shares_kept"] is not None and v["shares_held"] is not None]
    tied = sum(vest["shares_kept"] == vest["shares_held"] for vest in both)
    adjusted = sum(bool(lot["plan_adjusted_date"]) for lot in tables["employer_lot"])
    items = [
        item
        for ticker in sorted({file.ticker for file in files})
        for item in _open_items(tables, ticker)
    ]
    return [
        *lines,
        f"vest dates: {len(vests)}",
        f"shares kept match shares held: {tied} of {len(both)} vest dates in both files",
        f"lots with a plan wash-sale adjustment: {adjusted}",
        f"open: {len(items)}",
        *(f"  OPEN {item}" for item in items),
    ]


def import_employer(vault: Path) -> list[str]:
    """Load every plan file in one transaction and return a masked summary."""
    files = read_files(vault)
    tables = build_tables(files)
    with transaction(vault) as conn:
        _write(conn, tables)
    return _summary(files, tables)


def main() -> int:
    try:
        print("\n".join(import_employer(open_vault())))
    except (ImportStopped, VaultError) as error:
        print(f"Import stopped, database unchanged. {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
