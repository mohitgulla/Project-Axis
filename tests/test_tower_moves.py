"""The split of a change in net worth, on made-up transactions."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st
from made_up_vault import COPILOT, MOVES_FILES, RELEASES, build

from axis.copilot_snapshot import Account, Snapshot, Transaction
from axis.tower_moves import INCOME, MOVE, SPENDING, UNCLASSIFIED, classify
from axis.tower_net_worth import net_worth

TRANSFER = "INTERNAL_TRANSFER"
DAY = date(2030, 5, 10)
SALES = "library/derived/smpl/smpl_sales_2026.csv"
PAYSLIPS = "tax/2026/payslips.csv"
PAY_HEADER = (
    "pay_date,gross_ytd,pretax_401k_ytd,pretax_benefits_ytd,federal_withheld_ytd,"
    "medicare_withheld_ytd,california_withheld_ytd,sdi_withheld_ytd,status,source\n"
)


def account(id, type, institution="", manual=False):
    return Account(type, "", "", Decimal(0), False, False, manual, id, id, institution)


ACCOUNTS = [
    account("bank", "depository", "Sample Bank"),
    account("savings", "depository", "Sample Bank"),
    account("card", "credit", "Sample Bank"),
    account("card two", "credit", "Sample Bank"),
    account("broker", "investment", "Example Broker"),
    account("shares", "investment", "Sample Plan", manual=True),
]


def kinds(*rows, sales=()):
    """Classify (account, amount, type, name, days after DAY) and return the kinds in that order."""
    transactions = [
        Transaction(DAY + timedelta(days=later), Decimal(str(amount)), type, name, id)
        for id, amount, type, name, later in rows
    ]
    snapshot = Snapshot(ACCOUNTS, {}, {}, {}, transactions)
    found = classify(snapshot, sales)
    assert len(found) == len(rows)
    return [next(kind for row, kind in found if row is t) for t in transactions]


def test_income_spending_and_refunds():
    assert kinds(
        ("bank", -100, "INCOME", "Pay", 0),
        ("card", 30, "REGULAR", "Shop", 0),
        ("card", -5, "REGULAR", "Refund", 1),
    ) == [INCOME, SPENDING, SPENDING]


def test_a_transfer_between_own_accounts_is_a_move():
    out, back = ("bank", 100, TRANSFER, "Out", 0), ("savings", -100, TRANSFER, "In", 7)
    assert kinds(out, back) == [MOVE, MOVE]
    assert kinds(back, out) == [MOVE, MOVE]


@pytest.mark.parametrize(
    "other",
    [
        ("savings", -100, TRANSFER, "Too late", 8),
        ("savings", -99.99, TRANSFER, "Another amount", 0),
        ("savings", 100, TRANSFER, "Same direction", 0),
        ("bank", -100, TRANSFER, "Same account", 0),
    ],
)
def test_transfers_that_do_not_cancel_out_are_unclassified(other):
    assert kinds(("bank", 100, TRANSFER, "Out", 0), other) == [UNCLASSIFIED] * 2


def test_a_transfer_is_used_once_and_the_nearest_day_wins():
    assert kinds(
        ("bank", 100, TRANSFER, "Out", 0),
        ("savings", -100, TRANSFER, "Later", 3),
        ("savings", -100, TRANSFER, "Next day", 1),
    ) == [MOVE, UNCLASSIFIED, MOVE]


def test_a_card_payment_is_a_move():
    assert kinds(("bank", 80, TRANSFER, "Card", 0), ("card", -80, TRANSFER, "Paid", 1)) == [
        MOVE,
        MOVE,
    ]


@pytest.mark.parametrize("types", [("REGULAR", TRANSFER), (TRANSFER, "REGULAR")])
def test_a_card_payment_counts_as_zero_when_copilot_types_one_side_as_spending(types):
    bank, card = types
    assert kinds(("bank", 80, bank, "Card", 0), ("card", -80, card, "Paid", 1)) == [MOVE, MOVE]


def test_a_purchase_of_the_same_amount_is_not_a_card_payment():
    # A credit on one card next to a purchase on another, and a purchase next to money received.
    assert kinds(
        ("card", -80, TRANSFER, "Card credit", 0),
        ("card two", 80, "REGULAR", "Shop", 0),
    ) == [UNCLASSIFIED, SPENDING]
    assert kinds(
        ("card", 60, TRANSFER, "Sofa", 0),
        ("bank", -60, "INCOME", "Interest", 0),
    ) == [UNCLASSIFIED, INCOME]


def test_two_transfers_are_paired_before_a_transfer_and_a_purchase():
    assert kinds(
        ("card", -80, TRANSFER, "Paid", 0),
        ("bank", 80, "REGULAR", "Shop", 0),
        ("bank", 80, TRANSFER, "Card", 2),
    ) == [MOVE, SPENDING, MOVE]


def test_a_transfer_that_names_a_linked_investment_company_is_a_move():
    assert kinds(
        ("bank", 500, TRANSFER, "EXAMPLE BROKER web", 0),
        ("card", 40, TRANSFER, "Example Broker", 0),  # a card cannot fund it
        ("bank", 7, TRANSFER, "Sample Plan", 0),  # kept by hand, so not a linked company
        ("bank", 9, "REGULAR", "Example Broker", 0),
    ) == [MOVE, UNCLASSIFIED, UNCLASSIFIED, SPENDING]


def test_a_purchase_typed_as_a_transfer_is_unclassified():
    assert (
        kinds(
            ("card", 80, TRANSFER, "Sofa", 0),
            ("bank", 25, TRANSFER, "To a person", 0),
            ("bank", 0, TRANSFER, "Nothing", 0),
            ("bank", 1, "NEW_TYPE", "Unknown", 0),
        )
        == [UNCLASSIFIED] * 4
    )


@pytest.mark.parametrize("type", [TRANSFER, "INCOME"])
def test_the_money_from_an_employer_stock_sale_is_a_move(type):
    sale = [(DAY, Decimal(1000))]
    other = UNCLASSIFIED if type == TRANSFER else INCOME

    def kind(amount, later, id="bank"):
        return kinds((id, amount, type, "Deposit", later), sales=sale)[0]

    assert kind(-1000, 0) == kind(-999, 10) == MOVE
    assert kind(-998.99, 3) == kind(-1000.01, 3) == other
    assert kind(-1000, -1) == kind(-1000, 11) == other
    assert kind(-1000, 3, "card") == other
    deposits = [("bank", -1000, type, "Deposit", n) for n in (2, 3)]
    assert kinds(*deposits, sales=sale) == [MOVE, other]


@pytest.fixture
def folder(tmp_path):
    return build(tmp_path / "vault")


def moves(folder, name="YTD"):
    [found] = [r for r in net_worth(folder)["ranges"] if r["name"] == name]
    return found["change"], found["moves"]


def lines(m):
    parts = (m["added"], m["vested"], m["retirement"], m["unclassified"], m["rest"])
    return sum((part for part in parts if part is not None), Decimal(0))


def test_the_lines_of_a_range(folder):
    change, m = moves(folder)
    assert change == Decimal("750.25")
    assert m == {
        "added": Decimal(2600),
        "income": Decimal(4000),
        "spending": Decimal(-1400),
        "vested": Decimal(600),
        "retirement": None,
        "unclassified": Decimal(-80),
        "unclassified_count": 1,
        "rest": Decimal("-2369.75"),
        "notes": [
            "The vault has no usable payslips for 2026, so retirement contributions are inside "
            "the market change line."
        ],
    }


def test_every_range_adds_up(folder):
    data = net_worth(folder)
    assert len(data["ranges"]) == 7 and data["moves_problem"] is None
    for row in data["ranges"]:
        assert lines(row["moves"]) == row["change"]
        assert row["moves"]["added"] == row["moves"]["income"] + row["moves"]["spending"]


def test_a_range_leaves_out_its_first_day(folder):
    # 1D runs from the end of Jan 4 to the end of Jan 5.
    _, m = moves(folder, "1D")
    assert (m["income"], m["unclassified_count"], m["vested"]) == (0, 1, 0)


def test_a_year_without_vests_is_named(folder):
    _, m = moves(folder, "ALL")
    assert m["income"] == 13000
    assert (
        m["notes"][0] == "The vault has no vests for 2025. Any are inside the market change line."
    )
    (folder / RELEASES).unlink()
    change, m = moves(folder)
    assert m["vested"] is None and lines(m) == change
    assert m["notes"][0] == (
        "Cannot use the employer stock files, so vested shares are inside the market change line."
    )


def test_a_sale_in_the_vault_explains_its_deposit(folder):
    path = folder / COPILOT / "transactions.json"
    rows = json.loads(path.read_text())
    deposit = {
        "date": "2026-01-05",
        "amount": "-999.50",
        "type": TRANSFER,
        "name": "Deposit",
        "account_id": "id Sample Checking",
    }
    path.write_text(json.dumps([*rows, deposit]))
    assert moves(folder)[1]["unclassified_count"] == 2
    (folder / SALES).write_text(
        "trade_date,settlement_date,shares,price,proceeds,cost_basis,gain_loss,term,status,source\n"
        "2026-01-02,,20,50,1000,900,100,long,reported,sample\n"
    )
    assert moves(folder)[1]["unclassified_count"] == 1


def payslip(day, pay, saved, status="actual"):
    medicare = (Decimal(pay) * Decimal("0.0145")).quantize(Decimal("0.01"))
    return f"{day},{pay},{saved},0,0,{medicare},0,0,{status},sample\n"


def write_payslips(folder, *rows):
    (folder / PAYSLIPS).write_text(PAY_HEADER + "".join(rows))


def test_retirement_contributions_come_from_the_payslips(folder):
    write_payslips(
        folder,
        payslip("2026-01-02", 1000, 100),
        payslip("2026-01-05", 2000, 250),
        payslip("2026-12-31", 9000, 900, "ESTIMATE"),
    )
    change, m = moves(folder)
    # From the end of Jan 1, so the first payslip's period crosses the start.
    assert m["retirement"] == 150 and lines(m) == change
    assert m["notes"] == [
        "Retirement contributions count the payslip periods wholly inside the range. The vault's "
        "last payslip is from Jan 5, 2026. Any others are inside the market change line."
    ]
    change, m = moves(folder, "ALL")
    assert m["retirement"] == 250 and lines(m) == change
    assert m["notes"][-1].startswith("The vault has no usable payslips for 2025,")


def test_payslips_that_cannot_be_used_are_named(folder):
    write_payslips(folder, payslip("2026-01-02", 1000, 100).replace("1000", "about 1000", 1))
    change, m = moves(folder)
    assert m["retirement"] is None and lines(m) == change
    assert m["notes"][0] == "Cannot use payslips.csv row 1: cannot read gross_ytd."
    (folder / PAYSLIPS).unlink()
    (folder / PAYSLIPS).mkdir()
    assert moves(folder)[1]["notes"][0] == "Cannot open payslips.csv for 2026."


def test_a_snapshot_without_transactions_keeps_the_rest_of_the_tab(tmp_path):
    data = net_worth(build(tmp_path / "vault", leave_out=tuple(MOVES_FILES)))
    assert data["moves_problem"] == (
        "This Copilot snapshot has no transactions. The next daily pull adds them."
    )
    assert data["total"] == Decimal("102500.25")
    assert [row["moves"] for row in data["ranges"]] == [None] * 7


@given(
    st.lists(
        st.tuples(
            st.sampled_from([a.id for a in ACCOUNTS[:4]]),
            st.sampled_from([-50, -20, 20, 50]) | st.integers(-10_000, 10_000),
            st.sampled_from([TRANSFER, "INCOME", "REGULAR"]),
            st.just("Sample"),
            st.integers(0, 20),
        ),
        max_size=25,
    )
)
def test_paired_rows_always_cancel_out(rows):
    found = zip(rows, kinds(*rows), strict=True)
    assert sum(row[1] for row, kind in found if kind == MOVE) == 0
