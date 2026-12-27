"""A made-up vault for tests. Every name and figure is invented.

    uv run python tests/made_up_vault.py PORT [FILE ...]

builds one in a temporary folder and serves the app on it, for the browser tests. Each FILE is
left out, or damaged when it starts with `broken:`.
"""

import json
import os
import shutil
import sys
import tempfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

SAVED = datetime(2026, 1, 5, 17, tzinfo=UTC)

FILES = {
    "tax/2026/estimate.csv": """\
line,kind,amount,status,note
Sample shares,item,-9000,ESTIMATE,
Sample wash sales,item,1000,ESTIMATE,"two sample funds, added back"
First sample total,total,-8000,ESTIMATE,
Sample option roll,item,2500,ESTIMATE,only if it counts as a wash sale
Total with the sample roll,total,-5500,ESTIMATE,
""",
    "tax/2026/open_items.csv": """\
id,topic,status,detail,settled_by
1,Sample settled question,settled,Nothing left to do.,owner
2,Sample roll question,open,Does the sample roll count?,tax preparer
3,Sample expiry,open,Closes by itself.,expiry 2099-12-31
""",
    "tax/dont_buy_until.csv": """\
ticker,loss_date,last_day_of_window,reason
SMPLA,2020-01-02,2020-02-01,sample loss
SMPLB,2026-12-30,2099-01-29,sample call loss
""",
    "library/derived/tax/capital_gains_by_year.csv": """\
tax_year,net_short_term,net_long_term,total_net,carryover_in,carryover_out,\
wash_sale_adjustments_st,status,source
2025,1200,800,2000,0,0,300,filed (sample return),sample return
2026,-9500.25,500.25,-9000.00,0,-6000.00,,COMPUTED (sample),sample script
2026,-8600.40,600,-8000.40,0,-5000.40,1000,ESTIMATE,sample estimate
""",
    "library/derived/tax/wash_sales_2026.csv": """\
sold_account,sold_item,sale_date,loss_before_wash,replacement_item,replacement_account,\
replacement_date,likelihood,effect,on_broker_1099,status,source
Sample Brokerage 0001,SMPLA x10,2026-01-02,700.55,SMPLA,Sample Roth IRA 0003,2026-01-03,\
high (same fund),loss permanently disallowed,no,ESTIMATE,sample
Sample Brokerage 0001,SMPLB call,2026-01-02,299.45,SMPLB later call,Sample Brokerage 0001,\
2026-01-02,medium (different strike),deferred,unlikely,ESTIMATE,sample
""",
    "library/derived/tax/tax_estimate_2026.csv": """\
line,federal,california,status,source
Sample pay,100000,100000,ESTIMATE,sample
Sample interest,50,50,from transactions,sample
Sample dividends,25,25,from transactions,sample
Sample loss allowed,-3000,-3000,computed,sample
Less 401k pre-tax,-6000,-6000,ESTIMATE,sample
Sample income,97075,97075,ESTIMATE,sample
Sample deduction,16000,6000,ESTIMATE,sample
Sample investment tax,7,,ESTIMATE,sample
Total tax,12345,4321,ESTIMATE,sample
Total payments,12000,4400,ESTIMATE,sample
Balance due (+) or refund (-),345,-79,ESTIMATE,sample
""",
}

COPILOT = "library/snapshots/copilot/2026-01-05"


def _account(name: str, mask: str | None, balance: float, kind: str, sub: str, **flags) -> dict:
    return {
        "id": f"id {name}",
        "name": name,
        "mask": mask,
        "balance": balance,
        "type": kind,
        "subType": sub,
        "isUserHidden": False,
        "isUserClosed": False,
        "isManual": False,
        "institution": {"id": "sample", "name": "Sample Bank"},
        **flags,
    }


# They add up to 105,000.25 owned and 3,000 owed, as the last day of the history says.
ACCOUNTS = [
    _account(
        *("Sample Brokerage", "0001", 45000, "investment", "brokerage"),
        institution={"id": "broker", "name": "Example Broker"},
    ),
    _account("Sample Checking", "0002", 20000.25, "depository", "checking"),
    _account("Sample Savings", "0007", 5000, "depository", "savings"),
    _account("Example Company RSU", None, 15000, "investment", "other", isManual=True),
    _account("Sample Roth IRA", "0003", 12000, "investment", "roth"),
    _account("Sample 401k", "0008", 8000, "investment", "401k"),
    _account("Sample Travel Card", "0004", 3000, "credit", "credit card"),
    _account("Sample Store Card", "0006", 0, "credit", "credit card"),
    _account("Sample Hidden Coins", None, 700, "investment", "crypto", isUserHidden=True),
    _account("Sample Closed Account", "0009", 900, "investment", "brokerage", isUserClosed=True),
]


def _history() -> list[dict]:
    """Daily figures with a slow rise and one jump. The days before 2025 are never shown."""
    rows = [{"date": "2024-12-30", "assets": None, "debt": 5}]
    rows.append({"date": "2024-12-31", "assets": 1, "debt": 0})
    for n in range((date(2026, 1, 5) - date(2025, 1, 1)).days):
        day = date(2025, 1, 1) + timedelta(days=n)
        jump = 5000 if day >= date(2025, 7, 1) else 0
        rows.append({"date": day.isoformat(), "assets": 80000 + 50 * n + jump, "debt": 2000})
    return [*rows, {"date": "2026-01-05", "assets": 105000.25, "debt": 3000}]


HOLDING = {
    "account": {"id": "id Example Company RSU"},
    "security": {"type": "EQUITY", "symbol": "SMPL", "name": "Example Company"},
    "quantity": 300,
}

NET_WORTH_FILES = {
    "manual_accounts.csv": """\
name,group,currency,amount,as_of,usd_per_unit,rate_date,rate_source,note
Sample Deposit Abroad,cash,EUR,400,2025-12-20,1.25,2025-12-19,Sample Central Bank,sample
""",
    f"{COPILOT}/accounts.json": json.dumps({"accounts": ACCOUNTS}),
    f"{COPILOT}/holdings.json": json.dumps({"holdings": [HOLDING]}),
    f"{COPILOT}/networth_history.json": json.dumps(_history()),
    f"{COPILOT}/transaction_counts.json": "[]",
}


def _transaction(day: str, amount: str, kind: str, name: str, account: str) -> dict:
    return {
        "date": day,
        "amount": amount,
        "type": kind,
        "name": name,
        "account_id": f"id {account}",
    }


# This year: 4,000 in, 1,400 spent, a card payment, a move to the broker and a purchase that
# Copilot calls a transfer.
TRANSACTIONS = [
    _transaction("2025-06-02", "-6000", "INCOME", "Example Company Payroll", "Sample Checking"),
    _transaction("2025-06-10", "2000", "REGULAR", "Sample Rent", "Sample Checking"),
    _transaction("2025-07-01", "-3000", "INCOME", "Example Company Payroll", "Sample Checking"),
    _transaction("2026-01-02", "-4000", "INCOME", "Example Company Payroll", "Sample Checking"),
    _transaction("2026-01-02", "1500.50", "REGULAR", "Sample Rent", "Sample Travel Card"),
    _transaction("2026-01-02", "900", "INTERNAL_TRANSFER", "Sample Card Pay", "Sample Checking"),
    _transaction("2026-01-03", "-100.50", "REGULAR", "Sample Refund", "Sample Travel Card"),
    _transaction("2026-01-03", "500", "INTERNAL_TRANSFER", "Example Broker", "Sample Checking"),
    _transaction("2026-01-04", "-900", "INTERNAL_TRANSFER", "Thank You", "Sample Travel Card"),
    _transaction("2026-01-05", "80", "INTERNAL_TRANSFER", "Sample Sofa", "Sample Store Card"),
]

# What the split of a change reads besides the snapshot. The tab works without them.
RELEASES = "library/derived/smpl/smpl_rsu_releases_2026.csv"
MOVES_FILES = {
    f"{COPILOT}/transactions.json": json.dumps(TRANSACTIONS),
    RELEASES: """\
release_date,settlement_date,units_released,units_sold,release_price,sale_price,gain_loss_on_sold,\
source
2026-01-02,2026-01-05,20,8,50,50,0,sample
""",
}

# What the Projection screen reads besides the rest. The other tabs work without them.
ASSUMPTIONS, GOALS, UNVESTED = (
    "projection_assumptions.csv",
    "goals.csv",
    "unvested_shares.csv",
)
PROJECTION_FILES = {
    ASSUMPTIONS: """\
name,low,middle,high,reason
stock_growth,-10,5,10,sample forecast
employer_stock_growth,-20,5,20,sample guess
cash_growth,0,1,2,sample savings rate
salary_growth,0,3,5,sample pay survey
spending_growth,6,2,0,sample inflation
""",
    GOALS: """\
goal,amount_usd,by_date,set_on,note
net_worth,145000,2027-12-31,2026-01-02,sample goal
""",
    UNVESTED: """\
vest_date,shares,status,source
2026-01-02,20,actual,sample
2026-07-02,20,ESTIMATE,sample
2027-07-02,10.5,ESTIMATE,sample
2029-01-02,99,ESTIMATE,sample
""",
}

# What `broken:` does to a file: a cell that cannot be read, or a balance that does not add up.
DAMAGE = {
    "tax/2026/estimate.csv": ("-8000,", "about 8000,"),
    "manual_accounts.csv": ("1.25", "about 1.25"),
    ASSUMPTIONS: ("-10,", "about -10,"),
    f"{COPILOT}/accounts.json": ("20000.25", "19000.25"),
}


def build(folder: Path, leave_out: tuple[str, ...] = (), broken: tuple[str, ...] = ()) -> Path:
    """Write the files into *folder*, open to this user only, all saved on the same day."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    files = FILES | NET_WORTH_FILES | MOVES_FILES | PROJECTION_FILES
    if unknown := ({*leave_out} - files.keys()) | ({*broken} - DAMAGE.keys()):
        raise ValueError(f"no such file: {unknown}")
    for name, text in files.items():
        if name in leave_out:
            continue
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.replace(*DAMAGE[name]) if name in broken else text)
        os.utime(path, (SAVED.timestamp(), SAVED.timestamp()))
    return folder


def main(port: str, *names: str) -> int:
    from axis import tower

    broken = tuple(n.removeprefix("broken:") for n in names if n.startswith("broken:"))
    leave_out = tuple(n for n in names if not n.startswith("broken:"))
    folder = Path(tempfile.gettempdir()).resolve() / f"axis-made-up-vault-{port}"
    shutil.rmtree(folder, ignore_errors=True)
    os.environ["AXIS_DATA_DIR"] = str(build(folder, leave_out, broken))
    sys.argv = ["axis.tower", "--port", port]
    return tower.main()


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
