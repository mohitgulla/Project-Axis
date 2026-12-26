import sqlite3
from decimal import Decimal

import pytest

from axis import employer
from axis.db import ImportStopped, db_path
from axis.employer import COLUMNS, import_employer
from axis.vault import ENV_VAR

RELEASES, LOTS, SALES = "rsu_releases_2031", "rsu_lots_2031-06-30", "sales_2031"
REPORT = "Made-up report"
NO_NEXT_VEST = "  OPEN next vest date: not in any file, and it can fall inside a loss window"


def release(day="2031-02-10", released=10, sold=4, price="20.00", sale="19.50", gain="-2.00"):
    return [day, "", released, sold, price, sale, gain, REPORT]


def lot(day="2031-02-10", shares=6, total="120.00", each="20.00", adjusted="", number=1):
    return [day, adjusted, number, "short", total, each, shares, "yes" if adjusted else "", REPORT]


def sale(day="2031-05-01", price="15", gain="-50", term="long", status="reported"):
    return [day, "", 10, price, "150.00", "200.00", gain, term, status, REPORT]


@pytest.fixture
def vault(tmp_path, monkeypatch):
    path = tmp_path / "vault"
    path.mkdir(mode=0o700)
    monkeypatch.setenv(ENV_VAR, str(path))
    return path


def add(vault, name, *rows, header=None):
    path = vault / "library" / "derived" / "made" / f"made_{name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    kind = next(kind for kind in COLUMNS if name.startswith(kind))
    lines = [header or COLUMNS[kind].split(), *rows]
    path.write_text("".join(",".join(map(str, line)) + "\r\n" for line in lines), "utf-8-sig")


def query(vault, sql):
    conn = sqlite3.connect(db_path(vault))
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def test_a_vest_is_an_acquisition_with_tax_shares_apart(vault):
    # Two awards on one date: 10 released less 4, and 5 released less 2.
    add(vault, RELEASES, release(), release(released=5, sold=2, gain="-1.01"))
    add(vault, LOTS, lot(), lot(shares=3, total="60.00", number=2))
    lines = import_employer(vault)
    assert query(vault, "SELECT * FROM employer_vest") == [
        (1, "MADE", "2031-02-10", "20", "15", "6", "9", "9", "actual")
    ]
    assert query(
        vault,
        "SELECT shares_released, shares_for_tax, shares_kept, basis_per_share,"
        " tax_sale_proceeds, tax_sale_basis, tax_sale_gain FROM employer_release ORDER BY id",
    ) == [("10", "4", "6", "20", "78", "80", "-2"), ("5", "2", "3", "20", "38.99", "40", "-1.01")]
    assert "shares kept match shares held: 1 of 1 vest dates in both files" in lines


def test_shares_not_sold_for_tax(vault):
    add(vault, RELEASES, release(sold=0, sale="", gain=""))
    import_employer(vault)
    assert query(
        vault, "SELECT shares_kept, tax_sale_price, tax_sale_proceeds FROM employer_release"
    ) == [("10", None, "0")]
    assert query(vault, "SELECT shares_held FROM employer_vest") == [(None,)]


def test_plan_adjustment_has_its_own_column(vault):
    adjusted = lot(shares=2, total="43.50", each="21.75", adjusted="2031-02-01")
    add(vault, LOTS, lot(shares=4, total="80.00"), adjusted)
    import_employer(vault)
    assert query(
        vault,
        "SELECT basis_per_share, basis, plan_wash_adjustment, plan_adjusted_basis, vest_date,"
        " plan_adjusted_date FROM employer_lot ORDER BY id",
    ) == [
        ("20", "80", "0", "80", "2031-02-10", None),
        ("20", "40", "3.5", "43.5", "2031-02-10", "2031-02-01"),
    ]


def test_vest_price_can_come_from_the_release(vault):
    add(vault, RELEASES, release())
    add(vault, LOTS, lot(total="126.00", each="21.00", adjusted="2031-02-01"))
    import_employer(vault)
    assert query(vault, "SELECT basis, plan_wash_adjustment FROM employer_lot") == [("120", "6")]


def test_unknown_vest_price_stays_open(vault):
    add(vault, LOTS, lot(adjusted="2031-02-01"))
    lines = import_employer(vault)
    assert query(
        vault, "SELECT basis, plan_wash_adjustment, plan_adjusted_basis FROM employer_lot"
    ) == [(None, None, "120")]
    assert any("2031-02-10: no vest price" in line for line in lines)


def test_identical_lots_are_both_kept(vault):
    add(vault, LOTS, lot(), lot())
    import_employer(vault)
    assert query(vault, "SELECT shares_held FROM employer_vest") == [("12",)]


def test_only_the_latest_statement_counts_as_held(vault):
    add(vault, "rsu_lots_2031-03-31", lot())
    add(vault, LOTS, lot(shares=5, total="100.00"))
    import_employer(vault)
    assert query(vault, "SELECT shares_held FROM employer_vest") == [("5",)]
    assert query(vault, "SELECT count(*) FROM employer_lot") == [(2,)]


def test_shares_that_do_not_tie_are_open(vault):
    add(vault, RELEASES, release())
    add(vault, LOTS, lot(shares=5, total="100.00"))
    lines = import_employer(vault)
    assert "shares kept match shares held: 0 of 1 vest dates in both files" in lines
    assert "  OPEN vest 2031-02-10: shares kept and shares held differ" in lines


def test_labels_and_sources_are_kept(vault):
    estimate = sale("2031-05-02", price="", status="ESTIMATE until the report")
    add(vault, SALES, sale(term="long (inferred)"), estimate)
    lines = import_employer(vault)
    assert query(
        vault,
        "SELECT label, status, source, term, term_inferred, price, plan_basis"
        " FROM employer_sale ORDER BY id",
    ) == [
        ("actual", "reported", REPORT, "long", 1, "15", "200"),
        ("estimate", "ESTIMATE until the report", REPORT, "long", 0, None, "200"),
    ]
    assert lines[0] == "sales 2031: 2 rows, 1 actual, 1 estimate"
    assert "  OPEN sale 2031-05-02: estimate, waiting for the plan report" in lines
    assert "  OPEN sale 2031-05-01: the term is inferred" in lines


def test_estimated_release_marks_its_vest(vault):
    header = [*COLUMNS["rsu_releases"].split(), "status"]
    add(vault, RELEASES, [*release(), "ESTIMATE"], header=header)
    import_employer(vault)
    assert query(vault, "SELECT label FROM employer_vest") == [("estimate",)]


def test_an_actual_row_replaces_its_estimate(vault):
    add(vault, SALES, sale(status="ESTIMATE"))
    import_employer(vault)
    add(vault, SALES, sale())
    import_employer(vault)
    assert query(vault, "SELECT label FROM employer_sale") == [("actual",)]


def test_next_vest(vault):
    add(vault, LOTS, lot())
    assert NO_NEXT_VEST in import_employer(vault)
    add(vault, "next_vest", ["2031-01-01", "actual", REPORT])
    assert NO_NEXT_VEST in import_employer(vault)  # already past
    add(vault, "next_vest", ["2031-08-10", "ESTIMATE", REPORT])
    lines = import_employer(vault)
    assert NO_NEXT_VEST not in lines
    assert "  OPEN next vest 2031-08-10: estimate" in lines
    assert query(vault, "SELECT vest_date, label FROM employer_next_vest") == [
        ("2031-08-10", "estimate")
    ]


def test_missing_years_and_lots_are_open(vault):
    add(vault, LOTS, lot("2029-02-10"), lot())
    add(vault, SALES, sale("2031-07-01"))
    lines = import_employer(vault)
    assert "  OPEN vests 2030: in no file" in lines
    assert any("2 vest dates have no release row" in line for line in lines)
    assert any("which lots were sold, and the lots file is from before it" in x for x in lines)


def test_loading_twice_changes_nothing(vault):
    add(vault, RELEASES, release())
    add(vault, LOTS, lot())
    add(vault, SALES, sale())
    first = import_employer(vault)
    before = db_path(vault).read_bytes()
    assert import_employer(vault) == first
    assert db_path(vault).read_bytes() == before


def test_summary_shows_no_ticker(vault):
    add(vault, RELEASES, release())
    add(vault, SALES, sale())
    assert "made" not in " ".join(import_employer(vault)).lower()


@pytest.mark.parametrize(
    ("name", "rows"),
    [
        (RELEASES, [release(sold=11)]),
        (RELEASES, [release(gain="-9.77")]),
        (RELEASES, [release(price="x77")]),
        (RELEASES, [release(day="2030-02-10")]),
        (RELEASES, [release(day="2031-02-30")]),
        (RELEASES, [release()[:7]]),
        (RELEASES, []),
        (RELEASES, [release(), release(price="21.00", gain="-6.00")]),  # two vest prices
        (LOTS, [lot(total="177.00")]),
        (LOTS, [lot(day="2031-07-01")]),
        (LOTS, [lot(), lot(total="60.00", each="10.00", adjusted="2031-02-01")]),
        (SALES, [sale(gain="-77")]),
        (SALES, [sale(price="77")]),
        (SALES, [sale(term="maybe")]),
        (SALES, [sale(status="maybe 77")]),
        (SALES, [sale(status="")]),
        ("sales_old", [sale()]),
    ],
)
def test_failed_import_changes_nothing(vault, name, rows):
    add(vault, "sales_2030", sale("2030-05-01"))
    import_employer(vault)
    before = db_path(vault).read_bytes()
    add(vault, name, *rows)
    with pytest.raises(ImportStopped) as error:
        import_employer(vault)
    assert "77" not in str(error.value)
    assert "made" not in str(error.value).lower()
    assert db_path(vault).read_bytes() == before


def test_unexpected_columns_stop(vault):
    add(vault, SALES, sale(), header=["other", *COLUMNS["sales"].split()[1:]])
    with pytest.raises(ImportStopped, match="columns"):
        import_employer(vault)


def test_other_derived_folders_are_ignored(vault):
    other = vault / "library" / "derived" / "tax"
    other.mkdir(parents=True)
    (other / "old_unmatched_sales_2031.csv").write_text("x\n")
    with pytest.raises(ImportStopped, match="no employer stock files"):
        import_employer(vault)
    add(vault, SALES, sale())
    import_employer(vault)
    assert query(vault, "SELECT count(*) FROM employer_file") == [(1,)]


def test_long_numbers_are_masked(vault):
    number = "9" * 5 + "1111"
    add(vault, SALES, [*sale()[:-1], f"Report {number}"])
    import_employer(vault)
    assert query(vault, "SELECT source FROM employer_sale") == [("Report ..1111",)]


@pytest.mark.parametrize(("value", "text"), [("10.50", "10.5"), ("100", "100"), ("-0.00", "0")])
def test_exact_decimals(value, text):
    assert employer._text(Decimal(value)) == text


def test_command_reports_a_stop_without_a_traceback(vault, capsys):
    assert employer.main() == 1
    assert "database unchanged" in capsys.readouterr().err
