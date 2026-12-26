import csv
import io
import sqlite3

import pytest

from axis.activity import HEADER, ImportStopped, import_activity
from axis.db import db_path
from axis.events import TYPES

DAY = "1/5/2026"
CALL = "MADE 1/16/2026 Call $1,010.50"
PUT = "MADE 1/16/2026 Put $20.00"


def cash(code, amount="$5.00", day=DAY, text="Made up", instrument=""):
    return [day, day, day, instrument, text, code, "", "", amount]


def shares(code, qty, text="Made Up Co\nCUSIP: MADE", day=DAY, instrument="MADE"):
    return [day, day, day, instrument, text, code, qty, "", ""]


def stock(code, note, price, qty="200", amount="$9.00"):
    return [DAY, DAY, DAY, "MADE", f"Made Up Co\n{note}", code, qty, price, amount]


@pytest.fixture
def vault(tmp_path):
    path = tmp_path / "vault"
    path.mkdir(mode=0o700)
    (path / "accounts.csv").write_text(
        'last4,type\n1111,"individual, cash"\n0222,IRA\n3333,managed\n'
    )
    return path


@pytest.fixture
def load(vault):
    """Import made-up rows by account and return the events and the summary."""

    def run(**accounts):
        for name, rows in accounts.items():
            out = io.StringIO()
            tail = [[""], [""] * 9 + ["Made-up disclaimer."]]
            csv.writer(out).writerows([HEADER, *rows, *tail])
            path = vault / f"library/raw/robinhood/robinhood_transactions-x-{name[1:]}_2026.csv"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(out.getvalue())
        lines = import_activity(vault)
        conn = sqlite3.connect(db_path(vault))
        conn.row_factory = sqlite3.Row
        events = conn.execute(
            "SELECT e.*, a.account, a.trans_code, a.description, a.amount, p.account AS to_account,"
            " p.trans_code AS to_code, p.description AS to_description, p.amount AS to_amount"
            " FROM activity_event e JOIN activity a ON a.id = e.activity_id"
            " LEFT JOIN activity p ON p.id = e.partner_id ORDER BY e.activity_id"
        ).fetchall()
        conn.close()
        partners = {e["activity_id"]: e["partner_id"] for e in events}
        assert all(partners[to] == one for one, to in partners.items() if to)
        return events, lines

    return run


def reasons(events):
    return [event["open_reason"] for event in events]


def test_every_type_has_a_meaning(load):
    rows = []
    for code, kind in TYPES.items():
        text = PUT if code in ("OASGN", "OEXCS", "OCA") else "Made up"
        if not kind.ira_only:
            rows.append(
                shares(code, "1S" if code == "OEXCS" else "1", text)
                if kind.form == "shares"
                else cash(code)
            )
    ira = [cash(code) for code, kind in TYPES.items() if kind.ira_only]
    events, _ = load(_1111=rows, _0222=ira)
    assert {e["trans_code"]: e["kind"] for e in events} == {c: t.kind for c, t in TYPES.items()}


def test_income_in_the_ira_is_not_taxable(load):
    events, _ = load(
        _1111=[cash("CDIV"), cash("INT"), cash("MDIV"), cash("ABIP"), cash("GMPC"), cash("GOLD")],
        _0222=[cash("CDIV"), cash("INT"), cash("MTCH"), cash("DRFRO")],
    )
    income = {(e["account"], e["trans_code"]): e["income"] for e in events}
    assert income == {
        ("1111", "CDIV"): "taxable",
        ("1111", "INT"): "taxable",
        ("1111", "MDIV"): "taxable",
        ("1111", "ABIP"): "taxable",
        ("1111", "GMPC"): "none",
        ("1111", "GOLD"): "none",
        ("0222", "CDIV"): "not_taxable",
        ("0222", "INT"): "not_taxable",
        ("0222", "MTCH"): "not_taxable",
        ("0222", "DRFRO"): "none",
    }


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        (cash("NEW77"), "unknown Trans Code"),
        (cash("buy"), "unknown Trans Code"),
        (cash("CDIV", amount=""), "does not fit"),
        (shares("ACATI", "5"), "does not fit"),
        (cash("SPR"), "does not fit"),
        (shares("ITRF", "5", instrument=""), "does not fit"),
        (shares("OASGN", "1S", PUT), "wrong sign"),
        (shares("OEXCS", "1", PUT), "wrong sign"),
        (shares("OASGN", "1", "Reworded 77"), "option contract"),
        (cash("MTCH"), "not an IRA"),
        (cash("DRFRO"), "not an IRA"),
    ],
)
def test_a_row_without_a_known_meaning_stops_and_changes_nothing(vault, load, bad, message):
    load(_1111=[cash("ACH")])
    before = db_path(vault).read_bytes()
    with pytest.raises(ImportStopped, match=message) as error:
        load(_1111=[cash("ACH"), bad])
    assert "_2026.csv row 2" in str(error.value)
    assert "77" not in str(error.value)
    assert db_path(vault).read_bytes() == before


def test_transfer_between_own_accounts(load):
    events, lines = load(
        _1111=[cash("ITRF", "($50.00)"), shares("ITRF", "7S")],
        _3333=[cash("ITRF", "$50.00", text="Reworded"), shares("ITRF", "7")],
    )
    assert [(e["account"], e["quantity_change"], e["to_account"]) for e in events] == [
        ("1111", None, "3333"),
        ("1111", "-7", "3333"),
        ("3333", None, "1111"),
        ("3333", "7", "1111"),
    ]
    assert {e["income"] for e in events} == {"none"}
    assert "pairs: own_transfer 2" in lines
    assert "open: 0" in lines


def test_repeated_transfers_pair_one_to_one(load):
    out, back = cash("ITRF", "($50.00)"), cash("ITRF", "$50.00")
    events, _ = load(_1111=[out, out, out], _3333=[back], _0222=[back, back])
    assert not any(reasons(events))
    events, _ = load(_1111=[out, out, out, out, out])
    assert [bool(e["partner_id"]) for e in events].count(True) == 0  # which account is unclear


def test_one_extra_side_stays_open(load):
    events, _ = load(
        _1111=[cash("ITRF", "($50.00)")] * 2, _3333=[cash("ITRF", "$50.00")], _0222=[cash("ACH")]
    )
    assert sum(1 for e in events if e["partner_id"]) == 2
    assert [r for r in reasons(events) if r] == ["no other side"]


@pytest.mark.parametrize(
    "other",
    [
        cash("ITRF", "$50.00", day="1/6/2026"),
        cash("ITRF", "$50.01"),
        cash("ITRF", "($50.00)", text="Reworded"),
        cash("ACH", "$50.00"),
    ],
)
def test_transfers_that_do_not_match_stay_open(load, other):
    events, _ = load(_1111=[cash("ITRF", "($50.00)")], _3333=[other])
    assert events[0]["partner_id"] is None
    assert events[0]["open_reason"].startswith("no other side")


def test_two_rows_in_one_account_are_not_a_transfer(load):
    events, _ = load(_1111=[cash("ITRF", "($50.00)"), cash("ITRF", "$50.00")])
    assert reasons(events) == ["more than one possible match"] * 2


def test_open_events_are_listed_with_the_missing_file_and_no_values(load):
    _, lines = load(
        _1111=[shares("ITRF", "7S"), cash("FUTSWP", "($51.00)"), shares("SOFF", "3")],
        _3333=[cash("ACH", day="1/9/2026")],
        _0222=[cash("ACH", day="1/2/2026"), cash("ACH", day="1/9/2026")],
    )
    listed = [line for line in lines if "OPEN" in line]
    assert "open: 3" in lines
    assert listed[0] == (
        "  OPEN ..1111 2026-01-05 own_transfer, robinhood/robinhood_transactions-x-1111_2026.csv"
        " row 1: no other side; no file covers this date for ..3333"
    )
    assert "event contracts account has no file" in listed[1]
    assert "no basis" in listed[2]
    assert not any("MADE" in line or "51" in line for line in lines)


def test_a_later_file_closes_an_open_transfer(load):
    events, _ = load(_1111=[shares("ITRF", "7S")])
    assert events[0]["open_reason"]
    events, _ = load(_3333=[shares("ITRF", "7")])
    assert reasons(events) == ["", ""]


def test_split_pairs_old_and_new_shares(load):
    old = shares("SPR", "500S", "Made Up Co\nCUSIP: OLD")
    new = shares("SPR", "50", "Made Up Co\nCUSIP: NEW")
    events, _ = load(_1111=[old, new], _3333=[old])
    assert [(e["quantity_change"], e["to_description"]) for e in events[:2]] == [
        ("-500", "Made Up Co\nCUSIP: NEW"),
        ("50", "Made Up Co\nCUSIP: OLD"),
    ]
    assert reasons(events) == ["", "", "no other side"]


def test_contract_adjustment_pairs_bought_and_written_options(load):
    adjusted = PUT.replace("MADE", "MADE1")
    events, _ = load(
        _1111=[
            shares("OCA", "4S", PUT),  # bought: the old contract leaves
            shares("OCA", "4", adjusted, instrument="MADE1"),
            shares("OCA", "9", CALL),  # written: the old contract is closed
            shares("OCA", "9S", CALL.replace("MADE", "MADE1"), instrument="MADE1"),
            shares("OCA", "3", PUT),
        ]
    )
    assert [e["to_description"] for e in events[:2]] == [adjusted, PUT]
    assert events[2]["to_description"] == events[3]["description"]
    assert reasons(events) == ["", "", "", "", "no other side"]


@pytest.mark.parametrize(
    ("code", "qty", "contract", "side", "price", "word"),
    [
        ("OASGN", "2", PUT, "Buy", "$20.00", "Assigned"),
        ("OASGN", "2", CALL, "Sell", "$1,010.50", "Assigned"),
        ("OEXCS", "2S", PUT, "Sell", "$20.00", "Exercised"),
        ("OEXCS", "2S", CALL, "Buy", "$1,010.50", "Exercised"),
    ],
)
def test_exercise_and_assignment_link_to_the_stock_trade(
    load, code, qty, contract, side, price, word
):
    event = shares(code, qty, contract)
    events, _ = load(_1111=[event, stock(side, f"2 MADE Options {word}", price)])
    assert events[0]["to_code"] == side
    assert events[1]["kind"] == "option_stock_trade"
    assert events[1]["quantity_change"] is None
    # The wrong side, count or price is not a match, and both rows are listed.
    wrong_side = "Sell" if side == "Buy" else "Buy"
    for trade in (
        stock(wrong_side, f"2 MADE Options {word}", price),
        stock(side, f"3 MADE Options {word}", price),
        stock(side, f"2 MADE Options {word}", "$1.00"),
    ):
        events, _ = load(_3333=[event, trade])
        bad = [e for e in events if e["account"] == "3333"]
        assert {"no matching stock trade", "no exercise or assignment row"} <= set(reasons(bad))


def test_two_contracts_that_fit_the_same_trades_stay_open(load):
    later = PUT.replace("1/16/2026", "2/20/2026")
    note = "1 MADE Option Assigned"
    events, _ = load(
        _1111=[
            shares("OASGN", "1", PUT),
            shares("OASGN", "1", later),
            stock("Buy", note, "$20.00", "100", "$8.00"),
            stock("Buy", note, "$20.00", "100", "$9.00"),
        ]
    )
    assert reasons(events) == ["more than one possible match"] * 4


def test_expiry_keeps_the_side_that_closed(load):
    events, _ = load(
        _1111=[
            shares("OEXP", "3S", f"Option Expiration for {PUT}"),
            shares("OEXP", "3", f"Option Expiration for {CALL}"),
        ]
    )
    assert [e["quantity_change"] for e in events] == ["-3", "3"]


def test_running_again_leaves_the_database_file_as_it_was(vault, load):
    load(_1111=[cash("ITRF", "($50.00)"), cash("CDIV")], _3333=[cash("ITRF", "$50.00")])
    before = db_path(vault).read_bytes()
    import_activity(vault)
    assert db_path(vault).read_bytes() == before


def test_unknown_account_type_stops(vault, load):
    (vault / "accounts.csv").write_text("last4,type\n1111,trust\n")
    with pytest.raises(ImportStopped, match="type must start with"):
        load(_1111=[cash("ACH")])
