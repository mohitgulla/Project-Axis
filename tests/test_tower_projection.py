import json
from decimal import Decimal

import pytest
from made_up_vault import ASSUMPTIONS, COPILOT, GOALS, RELEASES, UNVESTED, build

from axis.tower_projection import CASES, projection

TAX = "library/derived/tax/tax_estimate_2026.csv"
SNAPSHOTS = "library/snapshots/copilot"


@pytest.fixture
def folder(tmp_path):
    return build(tmp_path / "vault")


def edit(folder, name, old, new):
    path = folder / name
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def transactions(folder, change):
    path = folder / COPILOT / "transactions.json"
    path.write_text(json.dumps(change(json.loads(path.read_text()))))


def figures(data):
    return {row["name"]: row["value"] for row in data["figures"]}


def without(folder, name):
    (folder / name).unlink()
    return projection(folder)


def test_starting_figures(folder):
    data = projection(folder)
    assert (data["sample"], data["problem"], data["goal_problem"]) == (False, None, None)
    assert (data["as_of"], data["end"]) == ("2026-01-05", "2028-12-31")
    assert figures(data) == {
        "Take-home pay, a year": Decimal(13000),
        "Spending, a year": Decimal(3400),
        "Unclassified transfers, not counted": Decimal(-80),
        # 20 and 10.5 shares, 60 % kept, at 50. One vest is in the balance, one is after 2028.
        "Unvested shares": Decimal(915),
        "Pre-tax 401k contributions, a year": Decimal(6000),
        "Tax due Apr 15, 2027": Decimal(266),
    }
    assert data["left_out"][:2] == [
        "Tax due or refunded in April 2026. library/derived/tax/tax_estimate_2025.csv is missing.",
        "Tax due or refunded in April 2028. library/derived/tax/tax_estimate_2027.csv is missing.",
    ]
    assert len(data["left_out"]) == 4


@pytest.mark.parametrize(("case", "reached"), [("low", False), ("middle", False), ("high", True)])
def test_each_case_against_the_goal(folder, case, reached):
    data = projection(folder)
    [goal] = data["goals"]
    assert (goal["amount"], goal["by"]) == (Decimal(145000), "2027-12-31")
    [result] = [row for row in goal["cases"] if row["case"] == case]
    [year] = [row for row in data["years"] if row["day"] == "2027-12-31"]
    [point] = [row for row in data["history"] if row["day"] == "2027-12-31"]
    assert result["value"] == year[case]["total"] == point[case]
    assert result["reached"] is reached
    assert result["gap"] == (None if reached else Decimal(145000) - result["value"])


def test_the_cases_differ_only_by_their_assumptions(folder):
    data = projection(folder)
    last = data["years"][-1]
    assert [row["day"] for row in data["years"]] == ["2026-12-31", "2027-12-31", "2028-12-31"]
    assert last["low"]["total"] < last["middle"]["total"] < last["high"]["total"]
    for case in CASES:
        lines = last[case]
        added = sum(v for name, v in lines.items() if name not in ("total", "sold"))
        assert added == lines["total"] and lines["start"] == Decimal("102500.25")
        assert lines["taxes"] == -266
    first = data["assumptions"][0]
    assert (first["name"], first["low"], first["reason"]) == (
        "stock_growth",
        -10,
        "sample forecast",
    )


def test_the_same_vault_always_gives_the_same_result(tmp_path):
    assert projection(build(tmp_path / "a")) == projection(build(tmp_path / "b"))


def test_a_changed_assumption_changes_the_result(folder):
    before = projection(folder)["history"][-1]
    edit(folder, ASSUMPTIONS, "stock_growth,-10,5,10", "stock_growth,-10,6,10")
    after = projection(folder)["history"][-1]
    assert after["middle"] > before["middle"]
    assert (after["low"], after["high"]) == (before["low"], before["high"])


def test_one_off_deposits_and_tax_payments_do_not_repeat(folder):
    def change(rows):
        def row(amount, kind, name):
            return {**rows[0], "date": "2025-08-01", "amount": amount, "type": kind, "name": name}

        return [
            *rows,
            row("-12000.01", "INCOME", "Example Company Payroll"),  # over 3 x 4,000
            row("-700", "INCOME", "Sample Interest"),
            row("5000", "REGULAR", "Irs Usataxpymt"),
            row("900", "REGULAR", "Franchise Tax Bo Payments"),
            row("40", "REGULAR", "Sample Hairshaper"),
        ]

    transactions(folder, change)
    data = projection(folder)
    assert figures(data)["Take-home pay, a year"] == 13000
    assert figures(data)["Spending, a year"] == 3440
    details = [row["detail"] for row in data["figures"]]
    assert "Left out: 1 more than 3 times the usual size" in details[0]
    assert "2 tax payments are left out" in details[1]


def test_only_the_last_12_months_count(folder):
    transactions(folder, lambda rows: [{**rows[0], "date": "2025-01-05"}, *rows])
    assert figures(projection(folder))["Take-home pay, a year"] == 13000


@pytest.mark.parametrize(
    ("kind", "problem"),
    [
        ("INCOME", "Starting salary is missing: Copilot has no payroll deposit"),
        ("REGULAR", "Starting spending is missing: Copilot has none"),
    ],
)
def test_a_missing_starting_figure_stops_the_projection(folder, kind, problem):
    transactions(folder, lambda rows: [row for row in rows if row["type"] != kind])
    data = projection(folder)
    assert data["problem"].startswith(problem)
    assert data["history"] == data["figures"] == data["goals"] == []


def test_a_snapshot_without_transactions(folder):
    data = without(folder, f"{COPILOT}/transactions.json")
    assert "no transactions, so pay and spending are missing" in data["problem"]


def test_no_starting_balances(folder):
    data = without(folder, f"{COPILOT}/accounts.json")
    assert data["problem"].startswith("Starting balances are missing. Cannot use the Copilot data")
    assert data["history"] == [] and data["as_of"] is None


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("name,low", "name,lowest", "the columns must be"),
        ("cash_growth", "gold_growth", "row 3: name must be one of these, once"),
        ("cash_growth", "stock_growth", "row 3: name must be one of these, once"),
        ("-10,5,10", "-10,five,10", "row 1: cannot read middle"),
        ("-10,5,10", "-100,5,10", "row 1: a rate must be above -100"),
        ("-10,5,10", "-10,5,101", "row 1: a rate must be above -100"),
        ("-10,5,10", "6,5,10", "row 1: low, middle and high are not in order"),
        ("6,2,0", "0,2,6", "row 5: low, middle and high are not in order"),
        ("sample forecast", "", "row 1: reason is blank"),
        ("cash_growth,0,1,2,sample savings rate\n", "", "no row for cash_growth"),
    ],
)
def test_a_damaged_assumption_stops_the_projection(folder, old, new, problem):
    edit(folder, ASSUMPTIONS, old, new)
    data = projection(folder)
    assert problem in data["problem"] and ASSUMPTIONS in data["problem"]
    assert "five" not in data["problem"] and data["history"] == []


def test_missing_assumptions_are_named(folder):
    assert without(folder, ASSUMPTIONS)["problem"] == f"{ASSUMPTIONS} is missing"


def test_a_missing_goal_is_named_and_the_projection_stays(folder):
    data = without(folder, GOALS)
    assert data["goal_problem"] == "goals.csv is missing"
    assert data["goals"] == [] and data["problem"] is None and data["history"]


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("net_worth,", "boat,", "row 1: goal must be net_worth"),
        ("145000", "lots", "row 1: cannot read amount_usd"),
        ("2027-12-31", "2029-01-01", "row 1: by_date is outside the projection"),
        ("2027-12-31", "2026-01-05", "row 1: by_date is outside the projection"),
        ("net_worth,145000,2027-12-31,2026-01-02,sample goal\n", "", "goals.csv has no goal"),
    ],
)
def test_a_damaged_goal_is_named(folder, old, new, problem):
    edit(folder, GOALS, old, new)
    data = projection(folder)
    assert problem in data["goal_problem"] and "lots" not in data["goal_problem"]
    assert data["goals"] == [] and data["history"]


def test_a_goal_on_any_day(folder):
    edit(folder, GOALS, "2027-12-31", "2027-06-10")
    data = projection(folder)
    assert data["goals"][0]["by"] == "2027-06-10"
    assert "2027-06-10" in [row["day"] for row in data["history"]]


@pytest.mark.parametrize(
    ("file", "figure", "left_out"),
    [
        (UNVESTED, "Unvested shares", "Unvested shares. unvested_shares.csv is missing."),
        (RELEASES, "Unvested shares", "Unvested shares. Cannot use the employer stock files."),
        (TAX, "Pre-tax 401k contributions, a year", "401k contributions. "),
        (TAX, "Tax due Apr 15, 2027", "Tax due or refunded in April 2027. "),
        ("manual_accounts.csv", None, "Accounts Copilot does not cover. manual_accounts.csv is"),
    ],
)
def test_other_missing_inputs_are_left_out_and_named(folder, file, figure, left_out):
    assert figure is None or figure in figures(projection(folder))
    data = without(folder, file)
    assert data["problem"] is None and data["history"]
    assert figure not in figures(data)
    assert any(text.startswith(left_out) for text in data["left_out"])


@pytest.mark.parametrize(
    ("file", "old", "new", "problem"),
    [
        (UNVESTED, "07-02,20", "07-02,some", "unvested_shares.csv row 2: cannot read shares"),
        (RELEASES, "2026-01-02,", "2026-01-06,", "no vest in the last 12 months"),
        (f"{COPILOT}/holdings.json", "SMPL", "OTHER", "no price for employer stock"),
        (TAX, "Less 401k pre-tax,-6000", "Less 401k pre-tax,6000", "is not a deduction"),
        (TAX, "Less 401k pre-tax,-6000", "Less 401k pre-tax,n/a", "cannot read federal"),
        (TAX, "Less 401k pre-tax", "Sample other line", "No line in"),
        (TAX, "refund (-),345,-79", "refund (-),345,", "cannot read california"),
    ],
)
def test_other_damaged_inputs_are_left_out_and_named(folder, file, old, new, problem):
    edit(folder, file, old, new)
    data = projection(folder)
    assert data["problem"] is None and data["history"]
    assert any(problem in text for text in data["left_out"])


def test_early_in_a_year_the_last_estimate_is_used(folder):
    (folder / TAX).rename(folder / TAX.replace("2026", "2025"))
    found = figures(projection(folder))
    assert found["Pre-tax 401k contributions, a year"] == 6000
    assert found["Tax due Apr 15, 2026"] == 266


def test_in_december_the_first_year_shown_is_the_next_one(folder):
    (folder / COPILOT).rename(folder / SNAPSHOTS / "2026-12-27")
    days = [row["day"] for row in projection(folder)["years"]]
    assert days == ["2027-12-31", "2028-12-31"]


def test_after_the_last_day_there_is_no_projection(folder):
    (folder / COPILOT).rename(folder / SNAPSHOTS / "2028-12-31")
    data = projection(folder)
    assert data["problem"] == "The projection ends on Dec 31, 2028"
    assert data["history"] == []
