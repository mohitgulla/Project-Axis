"""Load the Robinhood activity CSVs into the vault database.

    uv run python -m axis.activity

Tables:
- `activity_file`: each file loaded, with its hash and account.
- `activity`: each real event once. Identical rows are kept apart by `occurrence`.
- `activity_source`: every row of every file, pointing at its event.
- `activity_event`: what each non-trade row means, and its pair. See `axis.events`.

Amounts are stored as decimal text and dates as YYYY-MM-DD. Errors and the summary never
show a value from a file.
"""

import csv
import hashlib
import io
import json
import re
import sqlite3
import sys
from collections import Counter
from dataclasses import astuple, dataclass, fields
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from axis.db import ImportStopped, transaction
from axis.events import build_events
from axis.mask import mask_text
from axis.vault import VaultError, open_vault

HEADER = [
    "Activity Date",
    "Process Date",
    "Settle Date",
    "Instrument",
    "Description",
    "Trans Code",
    "Quantity",
    "Price",
    "Amount",
]
FILE_PREFIX = "robinhood_transactions-"
_FILE_NAME = re.compile(re.escape(FILE_PREFIX) + r".+-([0-9]{4})_[^/]+\.csv", re.IGNORECASE)
_NUMBER = re.compile(r"\$?((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?|\.[0-9]+)")
_DATE = re.compile(r"[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}")
_LAST4 = re.compile(r"[0-9]{4}")
_ACCOUNT_TYPE = re.compile(r"(individual|managed|ira)\b", re.IGNORECASE)
_CUSIP = re.compile(r"(\bCUSIP:? *)([0-9A-Z]{8}[0-9])(?![0-9A-Za-z])")
_LONG_NUMBER = re.compile(r"(?<![0-9])(?<![0-9]\.)[0-9]{3,}([0-9]{4})(?![0-9])")

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS activity_file (
        id INTEGER PRIMARY KEY,
        sha256 TEXT NOT NULL UNIQUE,
        path TEXT NOT NULL,
        account TEXT NOT NULL CHECK (length(account) = 4)
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS activity (
        id INTEGER PRIMARY KEY,
        account TEXT NOT NULL CHECK (length(account) = 4),
        activity_date TEXT NOT NULL,
        process_date TEXT NOT NULL,
        settle_date TEXT NOT NULL,
        instrument TEXT NOT NULL,
        description TEXT NOT NULL,
        trans_code TEXT NOT NULL,
        quantity TEXT,
        quantity_suffix TEXT NOT NULL,
        price TEXT,
        amount TEXT,
        row_key TEXT NOT NULL,
        occurrence INTEGER NOT NULL,
        UNIQUE (account, row_key, occurrence)
    ) STRICT""",
    """CREATE TABLE IF NOT EXISTS activity_source (
        file_id INTEGER NOT NULL REFERENCES activity_file (id),
        row_number INTEGER NOT NULL,
        activity_id INTEGER NOT NULL REFERENCES activity (id),
        PRIMARY KEY (file_id, row_number),
        UNIQUE (file_id, activity_id)
    ) STRICT""",
)


@dataclass(frozen=True)
class Row:
    """One dated CSV row. `quantity_suffix` is "S" or empty, as Robinhood wrote it."""

    activity_date: str
    process_date: str
    settle_date: str
    instrument: str
    description: str
    trans_code: str
    quantity: str | None
    quantity_suffix: str
    price: str | None
    amount: str | None

    @property
    def key(self) -> str:
        return hashlib.sha256(json.dumps(astuple(self)).encode()).hexdigest()


ROW_COLUMNS = ", ".join(field.name for field in fields(Row))


@dataclass(frozen=True)
class ActivityFile:
    path: str
    sha256: str
    account: str
    rows: list[Row]


def _is_cusip(code: str) -> bool:
    """Check the last digit, so an account number is not taken for a CUSIP."""
    total = 0
    for place, char in enumerate(code[:8]):
        value = int(char, 36) * (1 + place % 2)
        total += value // 10 + value % 10
    return (10 - total % 10) % 10 == int(code[8])


def mask_long_numbers(text: str) -> str:
    """Cut runs of seven or more digits to the last four. Keep CUSIPs and decimals."""
    parts, start = [], 0
    for match in _CUSIP.finditer(text):
        if _is_cusip(match[2]):
            parts += [_LONG_NUMBER.sub(r"..\1", mask_text(text[start : match.start()])), match[0]]
            start = match.end()
    return "".join(parts) + _LONG_NUMBER.sub(r"..\1", mask_text(text[start:]))


def parse_number(text: str) -> str | None:
    """Return exact decimal text, None for a blank, or raise ValueError."""
    text = text.strip()
    if not text:
        return None
    negative = text.startswith("(") and text.endswith(")")
    match = _NUMBER.fullmatch(text[1:-1] if negative else text)
    if not match:
        raise ValueError("not a number")
    digits = match[1].replace(",", "")
    value = f"{Decimal(digits):f}"
    if "." in value:
        value = value.rstrip("0").rstrip(".")
    return f"-{value}" if negative and Decimal(value) else value


def parse_date(text: str) -> str:
    if not _DATE.fullmatch(text.strip()):
        raise ValueError("not a date")
    return datetime.strptime(text.strip(), "%m/%d/%Y").date().isoformat()


def _parse_row(cells: list[str], where: str) -> Row:
    def read(column: str, parse, text: str | None = None):
        try:
            return parse(cells[HEADER.index(column)] if text is None else text)
        except ValueError:
            raise ImportStopped(f"{where}: cannot read {column}") from None

    quantity = cells[HEADER.index("Quantity")].strip()
    suffix = "S" if quantity.endswith("S") else ""
    if suffix and not quantity[:-1].strip():
        raise ImportStopped(f"{where}: cannot read Quantity")
    code = mask_long_numbers(cells[HEADER.index("Trans Code")].strip())
    if not code:
        raise ImportStopped(f"{where}: Trans Code is blank")
    return Row(
        activity_date=read("Activity Date", parse_date),
        process_date=read("Process Date", parse_date),
        settle_date=read("Settle Date", parse_date),
        instrument=mask_long_numbers(cells[HEADER.index("Instrument")].strip()),
        description=mask_long_numbers(cells[HEADER.index("Description")]),
        trans_code=code,
        quantity=read("Quantity", parse_number, quantity.removesuffix("S")),
        quantity_suffix=suffix,
        price=read("Price", parse_number),
        amount=read("Amount", parse_number),
    )


def parse_file(name: str, data: bytes) -> ActivityFile | None:
    """Read one CSV. Return None when it is not an activity export."""
    shown = mask_long_numbers(name)
    is_export = Path(name).name.lower().startswith(FILE_PREFIX)
    try:
        text = data.decode("utf-8-sig")
        records = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except (UnicodeDecodeError, csv.Error):
        raise ImportStopped(f"{shown}: not a readable CSV") from None
    if not records or records[0] != HEADER:
        if is_export:
            raise ImportStopped(f"{shown}: the columns are not the expected ones")
        return None
    match = _FILE_NAME.fullmatch(Path(name).name)
    if not match:
        raise ImportStopped(f"{shown}: name it {FILE_PREFIX}<name>-<last four>_<period>.csv")

    # The export ends with a blank row and a disclaimer in a tenth column.
    end = len(records) - 1
    last = records[end]
    if len(last) != len(HEADER) + 1 or any(last[:-1]) or not last[-1].strip():
        raise ImportStopped(f"{shown}: the closing disclaimer is missing, the file may be cut off")
    if not any(records[end - 1]):
        end -= 1
    rows = []
    for number, cells in enumerate(records[1:end], 1):
        where = f"{shown} row {number}"
        if len(cells) != len(HEADER):
            raise ImportStopped(f"{where}: expected {len(HEADER)} columns")
        rows.append(_parse_row(cells, where))
    return ActivityFile(shown, hashlib.sha256(data).hexdigest(), match[1], rows)


def tracked_accounts(vault: Path) -> dict[str, bool]:
    """Return the last four digits of every account in the vault's list, and if it is an IRA."""
    try:
        with open(vault / "accounts.csv", encoding="utf-8-sig", newline="") as file:
            accounts = {row["last4"]: row["type"] or "" for row in csv.DictReader(file)}
    except (OSError, KeyError):
        raise ImportStopped("accounts.csv is missing or has no last4 or type column") from None
    if not accounts or not all(_LAST4.fullmatch(account or "") for account in accounts):
        raise ImportStopped("accounts.csv: last4 must be four digits")
    types = {account: _ACCOUNT_TYPE.match(text.strip()) for account, text in accounts.items()}
    if not all(types.values()):
        raise ImportStopped("accounts.csv: type must start with individual, managed or IRA")
    return {account: match[0].lower() == "ira" for account, match in types.items()}


def read_exports(vault: Path) -> tuple[list[ActivityFile], list[str]]:
    """Read every CSV in the Robinhood folder. Also return the names of other CSVs."""
    raw = vault / "library" / "raw"
    exports, others = [], []
    for path in sorted((raw / "robinhood").rglob("*")):
        if path.suffix.lower() != ".csv":
            continue
        name = path.relative_to(raw).as_posix()
        export = parse_file(name, path.read_bytes())
        if export:
            exports.append(export)
        else:
            others.append(mask_long_numbers(name))
    if not exports:
        raise ImportStopped("no activity exports found")
    return exports, others


def _load(conn: sqlite3.Connection, export: ActivityFile) -> int:
    """Store one file and return how many new events it added."""
    known = conn.execute(
        "SELECT account FROM activity_file WHERE sha256 = ?", (export.sha256,)
    ).fetchone()
    if known:
        if known[0] != export.account:
            raise ImportStopped(f"{export.path}: same content as a file for another account")
        return 0
    file_id = conn.execute(
        "INSERT INTO activity_file (sha256, path, account) VALUES (?, ?, ?)",
        (export.sha256, export.path, export.account),
    ).lastrowid
    seen: Counter[str] = Counter()
    added = 0
    for number, row in enumerate(export.rows, 1):
        key = row.key
        seen[key] += 1
        # The nth copy in this file is the nth copy in any other file, so an overlap
        # ends at the higher count, not the sum.
        event = (export.account, key, seen[key])
        added += conn.execute(
            f"INSERT INTO activity ({ROW_COLUMNS}, account, row_key, occurrence)"
            f" VALUES ({', '.join('?' * 13)})"
            " ON CONFLICT (account, row_key, occurrence) DO NOTHING",
            (*astuple(row), *event),
        ).rowcount
        conn.execute(
            "INSERT INTO activity_source SELECT ?, ?, id FROM activity"
            " WHERE account = ? AND row_key = ? AND occurrence = ?",
            (file_id, number, *event),
        )
    return added


def _stored_rows(conn: sqlite3.Connection, export: ActivityFile) -> list[Row]:
    rows = conn.execute(
        f"SELECT {ROW_COLUMNS} FROM activity_file f"
        " JOIN activity_source s ON s.file_id = f.id JOIN activity a ON a.id = s.activity_id"
        " WHERE f.sha256 = ? AND a.account = f.account ORDER BY s.row_number",
        (export.sha256,),
    )
    return [Row(*row) for row in rows]


def _overlap_differences(conn: sqlite3.Connection) -> Counter[str]:
    """Count, by account, events missing from one of two files that both cover their date.

    The first and last day of a file can be partial, so they are left out. A difference
    can mean Robinhood changed a row between exports, which would store it twice.
    """
    spans = conn.execute(
        "SELECT f.id, f.account, min(a.activity_date), max(a.activity_date)"
        " FROM activity_file f JOIN activity_source s ON s.file_id = f.id"
        " JOIN activity a ON a.id = s.activity_id GROUP BY f.id"
    ).fetchall()
    events: dict[str, set[int]] = {}
    for one, account, first, last in spans:
        for two, other, first2, last2 in spans:
            if one != two and account == other:
                missing = conn.execute(
                    "SELECT a.id FROM activity_source s JOIN activity a ON a.id = s.activity_id"
                    " WHERE s.file_id = ? AND a.activity_date > ? AND a.activity_date < ?"
                    " AND a.id NOT IN"
                    " (SELECT activity_id FROM activity_source WHERE file_id = ?)",
                    (one, max(first, first2), min(last, last2), two),
                )
                events.setdefault(account, set()).update(row[0] for row in missing)
    return Counter({account: len(ids) for account, ids in events.items() if ids})


def import_activity(vault: Path) -> list[str]:
    """Load every activity export in one transaction and return a masked summary."""
    accounts = tracked_accounts(vault)
    exports, others = read_exports(vault)
    for export in exports:
        if export.account not in accounts:
            raise ImportStopped(f"{export.path}: account is not in accounts.csv")

    lines = []
    with transaction(vault) as conn:
        for statement in SCHEMA:
            conn.execute(statement)
        for export in exports:
            added = _load(conn, export)
            if _stored_rows(conn, export) != export.rows:
                raise ImportStopped(f"{export.path}: stored rows do not match the file")
            types = Counter(row.trans_code for row in export.rows)
            repeats = len(export.rows) - len(set(export.rows))
            lines.append(
                f"{export.path}: {len(export.rows)} rows, {repeats} repeats, {added} added, match"
            )
            lines.append("  " + ", ".join(f"{code} {n}" for code, n in sorted(types.items())))
        lines += [f"{name}: not an activity export, skipped" for name in others]
        spans = {
            account: (count, first, last)
            for account, count, first, last in conn.execute(
                "SELECT account, count(*), min(activity_date), max(activity_date)"
                " FROM activity GROUP BY account"
            )
        }
        for account in accounts:
            if account in spans:
                count, first, last = spans[account]
                lines.append(f"account ..{account}: {count} events, {first} to {last}")
            else:
                lines.append(f"account ..{account}: no file")
        lines += [
            f"CHECK account ..{account}: {count} events differ between overlapping files"
            for account, count in sorted(_overlap_differences(conn).items())
        ]
        iras = {account for account, is_ira in accounts.items() if is_ira}
        lines += build_events(conn, accounts, iras)
    return lines


def main() -> int:
    try:
        print("\n".join(import_activity(open_vault())))
    except (ImportStopped, VaultError) as error:
        print(f"Import stopped, database unchanged. {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
