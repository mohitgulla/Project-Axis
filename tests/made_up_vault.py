"""A made-up vault for tests. Every name and figure is invented.

    uv run python tests/made_up_vault.py PORT [FILE ...]

builds one in a temporary folder and serves the app on it, for the browser tests. Each FILE is
left out, or damaged when it starts with `broken:`.
"""

import os
import shutil
import sys
import tempfile
from datetime import UTC, datetime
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
Sample income,97075,97075,ESTIMATE,sample
Sample deduction,16000,6000,ESTIMATE,sample
Sample investment tax,7,,ESTIMATE,sample
Total tax,12345,4321,ESTIMATE,sample
Total payments,12000,4400,ESTIMATE,sample
Balance due (+) or refund (-),345,-79,ESTIMATE,sample
""",
}


def build(folder: Path, leave_out: tuple[str, ...] = (), broken: tuple[str, ...] = ()) -> Path:
    """Write the files into *folder*, open to this user only, all saved on the same day."""
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    if unknown := {*leave_out, *broken} - FILES.keys():
        raise ValueError(f"no such file: {unknown}")
    for name, text in FILES.items():
        if name in leave_out:
            continue
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.replace("-8000,", "about 8000,") if name in broken else text)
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
