import json
from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from made_up_vault import COPILOT, MOVES_FILES, NET_WORTH_FILES, build

from axis.tower_net_worth import START, _months_before, net_worth

MANUAL = "manual_accounts.csv"
SNAPSHOT = "library/snapshots/copilot"


def edit(folder, name, change):
    """Change one JSON answer of the made-up snapshot."""
    path = folder / COPILOT / f"{name}.json"
    body = json.loads(path.read_text())
    path.write_text(json.dumps(change(body) or body))


def edit_text(folder, name, old, new):
    path = folder / name
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def ranges(data):
    return {row["name"]: row for row in data["ranges"]}


@pytest.fixture
def folder(tmp_path):
    return build(tmp_path / "vault")


def test_total_groups_and_accounts_add_up(folder):
    data = net_worth(folder)
    assert (data["sample"], data["problem"], data["as_of"]) == (False, None, "2026-01-05")
    assert data["copilot_problem"] is data["manual_problem"] is None
    assert data["total"] == Decimal("102500.25")
    assert [(g["name"], g["value"]) for g in data["groups"]] == [
        ("cash", Decimal("25500.25")),
        ("taxable investments", Decimal(45000)),
        ("employer stock", Decimal(15000)),
        ("retirement", Decimal(20000)),
        ("credit cards", Decimal(-3000)),
    ]
    assert sum(g["value"] for g in data["groups"]) == data["total"]
    for group in data["groups"]:
        assert sum(a["value"] for a in group["accounts"]) == group["value"]
    assert data["check"] == {
        "matches": True,
        "accounts": Decimal("102000.25"),
        "copilot": Decimal("102000.25"),
        "difference": Decimal(0),
    }


def test_hidden_and_closed_accounts_are_left_out(folder):
    names = {a["name"] for g in net_worth(folder)["groups"] for a in g["accounts"]}
    assert len(names) == 9
    assert not {"Sample Hidden Coins", "Sample Closed Account"} & names


def test_only_the_hand_kept_copilot_entry_is_marked(folder):
    marked = [a["name"] for g in net_worth(folder)["groups"] for a in g["accounts"] if a["by_hand"]]
    assert marked == ["Example Company RSU"]


def test_a_manual_account_is_converted_and_added_to_every_day(folder):
    edit_text(folder, MANUAL, "400,2025-12-20,1.25", "1000.10,2025-12-20,0.012345")
    data = net_worth(folder)
    [deposit] = [a for a in data["groups"][0]["accounts"] if a["manual"]]
    assert deposit["value"] == data["manual_total"] == Decimal("12.35")  # 12.3462345 to the cent
    assert deposit["manual"] == {
        "currency": "EUR",
        "amount": Decimal("1000.10"),
        "as_of": "2025-12-20",
        "rate_date": "2025-12-19",
        "rate_source": "Sample Central Bank",
    }
    assert data["total"] == Decimal("102012.60")
    first, *_, last = data["history"]
    assert first == {"day": "2025-01-01", "value": Decimal("78012.35")}
    assert last == {"day": "2026-01-05", "value": data["total"]}


def test_a_manual_debt_lowers_the_total(folder):
    edit_text(folder, MANUAL, ",cash,", ",credit cards,")
    data = net_worth(folder)
    assert data["manual_total"] == Decimal(-500)
    assert data["total"] == Decimal("101500.25")


def test_the_history_starts_in_2025_and_keeps_its_jump(folder):
    data = net_worth(folder)
    values = {row["day"]: row["value"] for row in data["history"]}
    assert min(values) == "2025-01-01"
    assert len(values) == 370 and data["days_without_figure"] == 0
    assert values["2025-07-01"] - values["2025-06-30"] == 5050


def test_ranges(folder):
    found = ranges(net_worth(folder))
    assert {name: row["start"] for name, row in found.items()} == {
        "1D": "2026-01-04",
        "1W": "2025-12-29",
        "1M": "2025-12-05",
        "3M": "2025-10-05",
        "YTD": "2026-01-01",
        "1Y": "2025-01-05",
        "ALL": "2025-01-01",
    }
    whole = found["ALL"]
    assert whole["start_value"] == Decimal(78500)
    assert whole["change"] == Decimal("24000.25")
    assert whole["share"] == Decimal("0.3057")
    assert {row["end"] for row in found.values()} == {"2026-01-05"}


def test_no_range_starts_before_2025(folder):
    (folder / COPILOT).rename(folder / SNAPSHOT / "2025-02-03")
    found = ranges(net_worth(folder))
    assert {found[name]["start"] for name in ("3M", "YTD", "1Y", "ALL")} == {"2025-01-01"}
    assert found["1M"]["start"] == "2025-01-03"
    assert {row["end"] for row in found.values()} == {"2025-02-03"}


def test_a_day_without_a_figure_stays_empty(folder):
    def change(rows):
        rows = [r for r in rows if r["date"] != "2025-01-01"]
        next(r for r in rows if r["date"] == "2025-03-01")["assets"] = None
        return rows

    edit(folder, "networth_history", change)
    data = net_worth(folder)
    values = {row["day"]: row["value"] for row in data["history"]}
    assert values["2025-01-01"] is values["2025-03-01"] is None
    assert data["days_without_figure"] == 2
    assert ranges(data)["ALL"]["start"] == "2025-01-02"


def test_a_start_at_or_below_zero_has_no_share(folder):
    def change(rows):
        next(r for r in rows if r["date"] == "2025-01-01")["debt"] = 900_000

    edit(folder, "networth_history", change)
    row = ranges(net_worth(folder))["ALL"]
    assert row["share"] is None and row["change"] > 0


def test_balances_that_do_not_add_up_are_reported(tmp_path):
    data = net_worth(build(tmp_path / "vault", broken=(f"{COPILOT}/accounts.json",)))
    assert data["check"] == {
        "matches": False,
        "accounts": Decimal("101000.25"),
        "copilot": Decimal("102000.25"),
        "difference": Decimal(-1000),
    }
    assert data["total"] == Decimal("101500.25") == sum(g["value"] for g in data["groups"])
    assert data["history"][-1]["value"] == Decimal("102500.25")  # Copilot's own figure


def test_a_history_that_stops_early_cannot_be_checked(folder):
    edit(folder, "networth_history", lambda rows: rows[:-1])
    data = net_worth(folder)
    assert data["check"]["matches"] is False
    assert data["check"]["copilot"] is data["check"]["difference"] is None
    assert data["total"] == Decimal("102500.25")
    assert {row["end"] for row in data["ranges"]} == {"2026-01-04"}


def test_no_history_at_all(folder):
    edit(folder, "networth_history", lambda rows: rows[:2])
    data = net_worth(folder)
    assert data["ranges"] == [] and data["days_without_figure"] == 370


def test_the_newest_snapshot_is_used_and_never_an_older_one_instead(folder):
    newer = folder / SNAPSHOT / "2026-01-06"
    newer.mkdir()
    data = net_worth(folder)
    assert data["copilot_problem"] == (
        "Cannot use the Copilot data: snapshot 2026-01-06 is missing or incomplete"
    )
    assert data["total"] is None and data["history"] == []


@pytest.mark.parametrize("file", [f for f in NET_WORTH_FILES if f != MANUAL])
def test_a_missing_snapshot_file_leaves_only_the_manual_account(tmp_path, file):
    data = net_worth(build(tmp_path / "vault", leave_out=(file,)))
    assert "2026-01-05 is missing or incomplete" in data["copilot_problem"]
    assert data["total"] is data["as_of"] is data["check"] is None
    assert data["ranges"] == data["history"] == []
    assert [a["name"] for g in data["groups"] for a in g["accounts"]] == ["Sample Deposit Abroad"]


def test_no_snapshot_yet(tmp_path):
    data = net_worth(build(tmp_path / "vault", leave_out=(*NET_WORTH_FILES, *MOVES_FILES)))
    assert data["copilot_problem"] == f"Waiting for the first Copilot snapshot: {SNAPSHOT}"
    assert data["manual_problem"] == f"{MANUAL} is missing"
    assert not any(g["accounts"] for g in data["groups"])


@pytest.mark.parametrize("name", ["2026-13-45", "2026-02-30"])
def test_a_snapshot_with_an_impossible_date(folder, name):
    (folder / COPILOT).rename(folder / SNAPSHOT / name)
    assert net_worth(folder)["copilot_problem"].endswith("cannot read a date")


def test_a_history_with_an_impossible_date(folder):
    edit(folder, "networth_history", lambda rows: rows[:-1] + [{**rows[-1], "date": "soon"}])
    assert net_worth(folder)["copilot_problem"].endswith("cannot read a date")


@pytest.mark.parametrize(
    ("change", "kind"),
    [
        ({"type": "loan", "subType": "auto"}, "loan, auto"),
        ({"type": "depository", "subType": None}, "depository, no subtype"),
        ({"type": "investment", "subType": "crypto"}, "investment, crypto"),
        # Employer stock is known by all three: "other", kept by hand, and RSU in its name.
        ({"type": "investment", "subType": "other", "name": "Sample RSU"}, "investment, other"),
        ({"type": "investment", "subType": "other", "isManual": True}, "investment, other"),
    ],
)
def test_an_account_type_with_no_group_is_an_error(folder, change, kind):
    edit(folder, "accounts", lambda body: body["accounts"][0].update(change))
    data = net_worth(folder)
    assert data["copilot_problem"] == (
        f"Cannot use the Copilot snapshot 2026-01-05: no group for an account of type {kind}"
    )
    assert data["total"] is None
    assert "Sample Brokerage" not in str(data)


def test_a_missing_manual_file_leaves_copilots_part(tmp_path):
    data = net_worth(build(tmp_path / "vault", leave_out=(MANUAL,)))
    assert data["manual_problem"] == f"{MANUAL} is missing"
    assert data["total"] == Decimal("102000.25") == data["history"][-1]["value"]
    assert data["manual_total"] is None


@pytest.mark.parametrize(
    ("old", "new", "problem"),
    [
        ("name,group", "group,name", "the columns must be"),
        (",cash,", ",savings,", "row 1: group must be one of"),
        ("EUR", "euro", "row 1: cannot read currency"),
        (",400,", ",-400,", "row 1: amount is negative"),
        (",400,", ",four hundred,", "row 1: cannot read amount"),
        ("1.25", "0", "row 1: cannot read usd_per_unit"),
        ("1.25", "1e3", "row 1: cannot read usd_per_unit"),
        ("2025-12-19", "", "row 1: cannot read rate_date"),
        ("2025-12-20", "2025-12-32", "row 1: cannot read as_of"),
        ("Sample Central Bank", "", "row 1: rate_source is blank"),
        ("Sample Deposit Abroad", "", "row 1: name is blank"),
    ],
)
def test_a_damaged_manual_file_is_named_without_its_values(folder, old, new, problem):
    edit_text(folder, MANUAL, old, new)
    data = net_worth(folder)
    assert problem in data["manual_problem"]
    assert "hundred" not in data["manual_problem"] and "400" not in data["manual_problem"]
    assert data["manual_total"] is None
    assert data["total"] == Decimal("102000.25")


def test_files_that_cannot_be_opened(folder):
    (folder / MANUAL).unlink()
    (folder / MANUAL).mkdir()
    (folder / SNAPSHOT).chmod(0)
    try:
        data = net_worth(folder)
    finally:
        (folder / SNAPSHOT).chmod(0o700)
    assert data["manual_problem"] == f"Cannot open {MANUAL}"
    assert data["copilot_problem"] == f"Cannot open {SNAPSHOT}"


def test_a_manual_file_with_no_rows_is_not_a_problem(folder):
    header = (folder / MANUAL).read_text().splitlines()[0]
    (folder / MANUAL).write_text(header + "\n")
    data = net_worth(folder)
    assert data["manual_problem"] is data["manual_total"] is None


@given(st.dates(START, date(2040, 12, 31)), st.integers(1, 24))
def test_months_before_keeps_the_day_or_takes_the_last_one(day, months):
    before = _months_before(day, months)
    assert (day.year - before.year) * 12 + day.month - before.month == months
    assert before.day == day.day or (before.day < day.day and before.day >= 28)
