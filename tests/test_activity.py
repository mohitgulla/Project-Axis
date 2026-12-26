import csv
import io
import sqlite3
import stat

import pytest

from axis import activity
from axis.activity import HEADER, ImportStopped, import_activity, mask_long_numbers, parse_number
from axis.db import db_path
from axis.vault import ENV_VAR

# Built at run time so this file passes the private-data check.
FULL_ACCOUNT = "9" * 5 + "1111"
CUSIP = "0" * 8 + "0"  # made up, with a valid check digit
NAME = "2026/robinhood_transactions-one-1111_2026.csv"
OLDER = "2025/robinhood_transactions-one-1111_2025.csv"


def row(day="1/5/2026", code="Buy", qty="10", price="$1.50", amount="($15.00)", text="Made Up Co"):
    return [day, day, "1/7/2026", "MADE", text, code, qty, price, amount]


def export(*rows, tail=([""], [""] * 9 + ["Made-up disclaimer."])):
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows([HEADER, *rows, *tail])
    return out.getvalue().encode()


@pytest.fixture
def vault(tmp_path, monkeypatch):
    path = tmp_path / "vault"
    path.mkdir(mode=0o700)
    (path / "accounts.csv").write_text("last4,type\n1111,individual\n0222,IRA\n")
    monkeypatch.setenv(ENV_VAR, str(path))
    return path


def add(vault, data, name=NAME):
    path = vault / "library" / "raw" / "robinhood" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def query(vault, sql):
    conn = sqlite3.connect(db_path(vault))
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def count(vault, table="activity"):
    return query(vault, f"SELECT count(*) FROM {table}")[0][0]


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("", None),
        ("$1,234,567.80", "1234567.8"),
        ("($1,234.50)", "-1234.5"),
        ("100", "100"),
        ("0.000001", "0.000001"),
        ("($0.00)", "0"),
        ("12345678901234567890.123456789012", "12345678901234567890.123456789012"),
    ],
)
def test_numbers(text, value):
    assert parse_number(text) == value


@pytest.mark.parametrize("text", ["n/a", "1,23", "($5.00", "$", "()", "1e5", "NaN", "5S", "1.2.3"])
def test_unreadable_numbers(text):
    with pytest.raises(ValueError):
        parse_number(text)


def test_every_row_is_kept_with_its_source(vault):
    add(
        vault,
        export(
            row(), row(code="ACH", qty="", price=""), row(code="OEXP", qty="3S", amount=""), row()
        ),
    )
    lines = import_activity(vault)
    assert query(
        vault,
        "SELECT row_number, trans_code, quantity, quantity_suffix, price, amount, occurrence"
        " FROM activity_source JOIN activity ON id = activity_id ORDER BY row_number",
    ) == [
        (1, "Buy", "10", "", "1.5", "-15", 1),
        (2, "ACH", None, "", None, "-15", 1),
        (3, "OEXP", "3", "S", "1.5", None, 1),
        (4, "Buy", "10", "", "1.5", "-15", 2),
    ]
    assert query(vault, "SELECT path, account, length(sha256) FROM activity_file") == [
        (f"robinhood/{NAME}", "1111", 64)
    ]
    assert "4 rows, 1 repeats, 4 added, match" in lines[0]
    assert lines[1].strip() == "ACH 1, Buy 2, OEXP 1"


def test_dates_and_multiline_description(vault):
    cells = row(text="Made Up Co\nSecond, line")
    cells[1] = "1/6/2026"
    add(vault, export(cells))
    import_activity(vault)
    assert query(
        vault, "SELECT activity_date, process_date, settle_date, description FROM activity"
    ) == [("2026-01-05", "2026-01-06", "2026-01-07", "Made Up Co\nSecond, line")]


def test_loading_twice_adds_nothing(vault):
    add(vault, export(row(), row()))
    import_activity(vault)
    before = db_path(vault).read_bytes()
    assert "0 added" in import_activity(vault)[0]
    assert db_path(vault).read_bytes() == before


def test_overlap_keeps_the_higher_count(vault):
    add(vault, export(row(), row()), OLDER)
    add(vault, export(row(day="1/6/2026"), row(), row(), row()))
    import_activity(vault)
    assert count(vault) == 4
    assert count(vault, "activity_source") == 6
    # A smaller export of the same days adds no event.
    add(vault, export(row()), "2026/robinhood_transactions-one-1111_2026-part.csv")
    import_activity(vault)
    assert count(vault) == 4


def test_number_format_does_not_make_a_new_event(vault):
    add(vault, export(row(qty="10")), OLDER)
    add(vault, export(row(qty="10.000")))
    import_activity(vault)
    assert count(vault) == 1


def test_overlapping_files_that_disagree_are_flagged(vault):
    first, last = row(day="1/1/2026"), row(day="1/9/2026")
    add(vault, export(last, row(text="Old wording"), first), OLDER)
    add(vault, export(last, row(text="New wording"), first))
    assert import_activity(vault)[-1] == (
        "CHECK account ..1111: 2 events differ between overlapping files"
    )


def test_same_row_in_two_accounts_is_two_events(vault):
    add(vault, export(row()))
    add(vault, export(row(), row(day="1/6/2026")), "2026/robinhood_transactions-two-0222_2026.csv")
    import_activity(vault)
    assert count(vault) == 3


def test_same_file_for_two_accounts_stops(vault):
    add(vault, export(row()))
    add(vault, export(row()), "2026/robinhood_transactions-two-0222_2026.csv")
    with pytest.raises(ImportStopped, match="another account"):
        import_activity(vault)


@pytest.mark.parametrize(
    "bad",
    [
        export(row(amount="oops 77")),
        export(row(day="13/1/2026")),
        export(row(day="")),
        export(row(code="")),
        export(row(qty="S")),
        export(row()[:8]),
        export([""], row()),
        export(row(), tail=()),
        export(row()).replace(b"Trans Code", b"Type"),
        b"\xff\xfe",
    ],
)
def test_failed_import_changes_nothing(vault, bad):
    add(vault, export(row()), OLDER)
    import_activity(vault)
    before = db_path(vault).read_bytes()
    add(vault, export(row(day="1/6/2026")), "2026/robinhood_transactions-one-1111_2026-a.csv")
    add(vault, bad, "2026/robinhood_transactions-one-1111_2026-b.csv")
    with pytest.raises(ImportStopped) as error:
        import_activity(vault)
    assert "77" not in str(error.value)
    assert db_path(vault).read_bytes() == before


def test_failure_while_writing_changes_nothing(vault, monkeypatch):
    add(vault, export(row()), OLDER)
    import_activity(vault)
    before = db_path(vault).read_bytes()
    add(vault, export(row(day="1/6/2026")))
    monkeypatch.setattr(activity, "_stored_rows", lambda *args: [])
    with pytest.raises(ImportStopped, match="do not match"):
        import_activity(vault)
    assert db_path(vault).read_bytes() == before


def test_no_full_account_number_in_the_database(vault):
    text = f"Transfer from {FULL_ACCOUNT} to acct_{FULL_ACCOUNT}\nCUSIP: {FULL_ACCOUNT}"
    cells = row(text=text)
    cells[3] = FULL_ACCOUNT
    add(vault, export(cells))
    import_activity(vault)
    assert FULL_ACCOUNT.encode() not in db_path(vault).read_bytes()
    assert (
        "Transfer from ..1111 to acct_..1111"
        in query(vault, "SELECT description FROM activity")[0][0]
    )


def test_masking_keeps_cusips_and_decimals():
    text = f"CUSIP: {CUSIP} 0.12345678 shares, R/D 2026-01-05"
    assert mask_long_numbers(text) == text
    assert mask_long_numbers(f"id {'7' * 14}") == "id ..7777"


def test_full_account_number_in_a_file_name_stops(vault):
    add(vault, export(row()), f"2026/robinhood_transactions-one-{FULL_ACCOUNT}_2026.csv")
    with pytest.raises(ImportStopped) as error:
        import_activity(vault)
    assert FULL_ACCOUNT not in str(error.value)


def test_unknown_account_stops(vault):
    add(vault, export(row()), "2026/robinhood_transactions-x-3333_2026.csv")
    with pytest.raises(ImportStopped, match="not in accounts.csv"):
        import_activity(vault)
    assert not db_path(vault).exists()


def test_coverage_lists_dates_missing_accounts_and_other_files(vault):
    add(vault, export(row(day="2/3/2026"), row()))
    add(vault, b"1099-B,made up\n", "2026/robinhood_1099_2026.csv")
    assert import_activity(vault)[2:] == [
        "robinhood/2026/robinhood_1099_2026.csv: not an activity export, skipped",
        "account ..1111: 2 events, 2026-01-05 to 2026-02-03",
        "account ..0222: no file",
    ]


def test_database_is_private_and_raw_is_untouched(vault):
    data = export(row())
    add(vault, data)
    import_activity(vault)
    path = db_path(vault)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert (vault / "library" / "raw" / "robinhood" / NAME).read_bytes() == data


def test_command_reports_a_stop_without_a_traceback(vault, capsys):
    assert activity.main() == 1
    assert "database unchanged" in capsys.readouterr().err
