from datetime import date
from decimal import Decimal

import pytest
from made_up_vault import FILES, SAVED, build

from axis.tower_taxes import taxes

TODAY = date(2026, 1, 6)
ESTIMATE = "tax/2026/estimate.csv"
GAINS = "library/derived/tax/capital_gains_by_year.csv"


def view(folder, today=TODAY):
    data = taxes(folder, today)
    return data, *data["years"]


def test_a_full_year_shows_the_cells_of_its_files(tmp_path):
    data, full, _ = view(build(tmp_path / "vault"))
    assert (data["sample"], data["problem"], data["open_year"]) == (False, None, 2026)
    assert data["as_of"] == SAVED.isoformat()
    lines = [(row["line"], row["kind"], row["amount"]) for row in full["lines"]["rows"]]
    assert lines == [
        ("Sample shares", "item", Decimal(-9000)),
        ("Sample wash sales", "item", Decimal(1000)),
        ("First sample total", "total", Decimal(-8000)),
        ("Sample option roll", "item", Decimal(2500)),
        ("Total with the sample roll", "total", Decimal(-5500)),
    ]
    assert [row["amount"] for row in full["summary"]["totals"]] == [Decimal(-8000), Decimal(-5500)]
    assert [(row["federal"], row["california"]) for row in full["summary"]["tax"]] == [
        (Decimal(12345), Decimal(4321)),
        (Decimal(12000), Decimal(4400)),
        (Decimal(345), Decimal(-79)),
    ]
    assert len(full["tax"]["rows"]) == 11
    assert [row["loss"] for row in full["wash_sales"]["rows"]] == [
        Decimal("700.55"),
        Decimal("299.45"),
    ]
    for name, section in full.items():
        if name != "year":
            assert section["sources"] and not section["waiting"] and not section["problems"]
            assert {source["saved"] for source in section["sources"]} == {SAVED.isoformat()}


def test_every_amount_on_the_page_is_a_cell_of_a_file(tmp_path):
    _, *years = view(build(tmp_path / "vault"))
    cells = {
        Decimal(cell)
        for text in FILES.values()
        for line in text.splitlines()
        for cell in line.split(",")
        if cell.lstrip("-").replace(".", "", 1).isdigit()
    }

    def amounts(value):
        if isinstance(value, Decimal):
            yield value
        elif isinstance(value, dict | list):
            for part in value.values() if isinstance(value, dict) else value:
                yield from amounts(part)

    shown = set(amounts(years))
    assert shown and shown <= cells


def test_gains_name_the_total_they_split_and_what_is_missing(tmp_path):
    _, full, empty = view(build(tmp_path / "vault"))
    gains = full["gains"]
    assert [row["splits"] for row in gains["rows"]] == ["First sample total", None]
    assert gains["rows"][1]["wash_sale_adjustments_st"] is None  # blank, not 0
    assert gains["missing"] == ["No split by term or carryover for: Total with the sample roll"]
    assert [row["year"] for row in gains["filed"]] == [2025]
    assert empty["gains"]["filed"] == gains["filed"]


def test_an_empty_year_says_what_each_part_waits_for(tmp_path):
    _, _, empty = view(build(tmp_path / "vault"))
    assert empty["summary"]["waiting"] == [
        "Waiting for the first 2027 capital gains estimate: tax/2027/estimate.csv",
        "Waiting for the first 2027 full tax estimate: library/derived/tax/tax_estimate_2027.csv",
    ]
    assert empty["gains"]["missing"] == [f"Waiting for a 2027 row in {GAINS}"]
    for name in ("lines", "wash_sales", "tax", "open_items"):
        assert empty[name]["waiting"] and not empty[name]["rows"] and not empty[name]["sources"]
    # The payment dates come from the tax rules, so they are there from the start.
    assert [row["date"] for row in empty["key_dates"]["rows"]] == [
        "2027-04-15",
        "2027-06-15",
        "2027-09-15",
        "2028-01-18",
    ]


@pytest.mark.parametrize("file", FILES)
def test_a_missing_file_is_named_and_the_rest_stays(tmp_path, file):
    _, full, _ = view(build(tmp_path / "vault", leave_out=(file,)))
    waiting = {name for name, part in full.items() if name != "year" and part["waiting"]}
    expected = {
        ESTIMATE: {"summary", "lines"},
        "tax/2026/open_items.csv": {"open_items", "key_dates"},
        "tax/dont_buy_until.csv": {"dont_buy", "key_dates"},
        GAINS: {"gains"},
        "library/derived/tax/wash_sales_2026.csv": {"wash_sales"},
        "library/derived/tax/tax_estimate_2026.csv": {"summary", "tax"},
    }
    assert waiting == expected[file]
    assert all(file in full[name]["waiting"][0] for name in waiting)


def test_an_empty_vault_has_no_figures(tmp_path):
    folder = build(tmp_path / "vault", leave_out=tuple(FILES))
    data, *years = view(folder)
    assert (data["as_of"], data["open_year"]) == (None, 2026)
    for year in years:
        assert not year["summary"]["totals"] and not year["gains"]["filed"]


@pytest.mark.parametrize(
    ("file", "old", "new", "problem"),
    [
        (ESTIMATE, "-8000", "about 8000", "estimate.csv row 3: cannot read amount"),
        (ESTIMATE, ",item,-9000", ",subtotal,-9000", "row 1: kind must be item or total"),
        (ESTIMATE, "line,kind", "kind,line", "the columns must be"),
        (GAINS, "2025,1200", "FY25,1200", "row 1: cannot read tax_year"),
        ("tax/dont_buy_until.csv", "2020-02-01", "2020-02-31", "cannot read last_day_of_window"),
    ],
)
def test_a_damaged_file_shows_no_figures_and_no_values(tmp_path, file, old, new, problem):
    folder = build(tmp_path / "vault")
    path = folder / file
    path.write_text(path.read_text().replace(old, new, 1))
    _, full, _ = view(folder)
    name = {ESTIMATE: "lines", GAINS: "gains"}.get(file, "dont_buy")
    assert not full[name]["rows"] and not full[name]["sources"]
    [found] = full[name]["problems"]
    assert problem in found
    assert new not in found or file == ESTIMATE and new == "kind,line"


def test_a_file_that_cannot_be_opened(tmp_path):
    folder = build(tmp_path / "vault", leave_out=(ESTIMATE,))
    (folder / ESTIMATE).mkdir(parents=True)
    _, full, _ = view(folder)
    assert full["lines"]["problems"] == [f"Cannot open {ESTIMATE}"]


def test_a_tax_line_that_is_not_there_is_listed(tmp_path):
    folder = build(tmp_path / "vault")
    path = folder / "library/derived/tax/tax_estimate_2026.csv"
    path.write_text(path.read_text().replace("Total payments", "Payments"))
    _, full, _ = view(folder)
    assert full["summary"]["missing"] == [
        "No line in library/derived/tax/tax_estimate_2026.csv: Total payments"
    ]


def test_key_dates_and_windows_follow_the_given_day(tmp_path):
    folder = build(tmp_path / "vault")
    _, full, _ = view(folder, date(2026, 4, 15))
    assert [row["ended"] for row in full["dont_buy"]["rows"]] == [True, False]
    dates = [(row["date"], row["detail"], row["past"]) for row in full["key_dates"]["rows"]]
    assert dates == [
        ("2026-04-15", "Federal, California", False),
        ("2026-06-15", "Federal, California", False),
        ("2026-09-15", "Federal", False),  # California asks for nothing in September
        ("2027-01-15", "Federal, California", False),
        ("2099-01-29", "SMPLB", False),
        ("2099-12-31", "Sample expiry", False),
    ]
    _, full, _ = view(folder, date(2026, 4, 16))
    dates = [(row["date"], row["past"]) for row in full["key_dates"]["rows"]]
    assert dates[0] == ("2026-06-15", False) and dates[-1] == ("2026-04-15", True)


def test_settled_items_come_last_and_long_numbers_are_cut(tmp_path):
    folder = build(tmp_path / "vault")
    path = folder / "tax/2026/open_items.csv"
    path.write_text(path.read_text().replace("Does the sample", f"Account {'1' * 8}2222. Does the"))
    _, full, _ = view(folder)
    rows = full["open_items"]["rows"]
    assert [row["id"] for row in rows] == ["2", "3", "1"]
    assert "..2222" in rows[0]["detail"] and "1" * 8 not in rows[0]["detail"]
