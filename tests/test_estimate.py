"""The vault files and reports of the tax estimate. All figures are made up."""

import csv
import stat

import pytest

from axis import estimate as module
from axis.estimate import INPUT_NAMES, PAYSLIP_COLUMNS, EstimateStopped, main, run
from axis.vault import ENV_VAR

# 1.45% of 98,000 and of 198,000; then 1.45% of 298,000 plus 0.9% of 98,000
JUNE = "2026-06-12,100000,10000,2000,15000,1421,6000,1300,actual,Made-up payslip"
SEPTEMBER = "2026-09-11,200000,20000,2000,30000,2871,12000,2600,actual,Made-up payslip"
DECEMBER = "2026-12-31,300000,20000,2000,50000,5203,20000,3900,ESTIMATE,Made-up payslip"
QUESTIONS = "question,name,change,source"
INPUTS = "name,date,amount,status,source"


@pytest.fixture
def vault(tmp_path, monkeypatch):
    path = tmp_path / "vault"
    (path / "tax" / "2026").mkdir(parents=True)
    path.chmod(0o700)
    monkeypatch.setenv(ENV_VAR, str(path))
    payslips(path, JUNE, SEPTEMBER, DECEMBER)
    inputs(path)
    write(path, "estimate_questions", QUESTIONS)
    return path


def write(vault, name, *lines, year=2026):
    path = vault / "tax" / str(year) / f"{name}.csv"
    path.parent.mkdir(exist_ok=True)
    path.write_text("".join(f"{line}\r\n" for line in lines), "utf-8-sig")


def payslips(vault, *rows, year=2026):
    write(vault, "payslips", ",".join(PAYSLIP_COLUMNS), *rows, year=year)


def inputs(vault, *extra, year=2026, **changes):
    amounts = dict.fromkeys(INPUT_NAMES, "0") | {"interest": "4000", "ordinary_dividends": "3000"}
    amounts |= {"short_term_gain": "-50000", "earlier_state_tax_paid": "1100"} | changes
    rows = [f"{name},,{amount},actual,Made up" for name, amount in amounts.items() if amount]
    write(vault, "estimate_inputs", INPUTS, *rows, *extra, year=year)


def report(vault, name="tax_estimate", year=2026):
    with open(vault / "reports" / str(year) / f"{name}.csv", newline="") as file:
        return list(csv.DictReader(file))


def line(vault, name, scenario="as entered"):
    rows = [r for r in report(vault) if (r["scenario"], r["line"]) == (scenario, name)]
    assert len(rows) == 1
    return rows[0]["federal"], rows[0]["california"]


def stopped(vault, message):
    with pytest.raises(EstimateStopped) as error:
        run(vault, 2026)
    assert message in str(error.value)
    assert not (vault / "reports").exists()


def test_the_report_has_the_calculated_figures(vault):
    # The same person as in test_tax_estimate.test_a_plain_year, without estimated payments.
    summary = run(vault, 2026)
    assert summary == [
        "2026 estimate saved: 0 open questions, each shown both ways",
        "payslips: 3, the last 2026-12-31 (ESTIMATE)",
    ]
    assert line(vault, "wages") == ("278000.00", "278000.00")
    assert line(vault, "deduction") == ("25000.00", "5900.00")
    assert line(vault, "income_tax") == ("58719.25", "21890.86")  # 58,448 + 35% of 775
    assert line(vault, "additional_medicare_tax") == ("882.00", "")
    assert line(vault, "exemption_credit") == ("", "104.00")
    assert line(vault, "balance_due") == ("8871.25", "1890.86")
    assert line(vault, "short_term_carryover_out") == ("47000.00", "47000.00")
    assert {row["status"] for row in report(vault)} == {"ESTIMATE"}


def test_reports_are_private_and_the_same_on_a_second_run(vault):
    run(vault, 2026)
    folder = vault / "reports" / "2026"
    first = {path.name: path.read_bytes() for path in folder.iterdir()}
    run(vault, 2026)
    assert {path.name: path.read_bytes() for path in folder.iterdir()} == first
    assert first.keys() == {"tax_estimate.csv", "tax_payments.csv"}
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    assert {stat.S_IMODE(path.stat().st_mode) for path in folder.iterdir()} == {0o600}


def test_questions_are_shown_both_ways(vault):
    write(
        vault,
        "estimate_questions",
        QUESTIONS,
        "Does the made-up swap count?,short_term_gain,48000,Made up",
        "Is the transfer taxable?,other_income,10000,Made up",
        "Is the transfer taxable?,interest,-4000,Made up",
    )
    assert run(vault, 2026)[0].startswith("2026 estimate saved: 2 open questions")
    assert line(vault, "net_capital_gain_or_loss") == ("-50000.00", "-50000.00")
    swap = "Does the made-up swap count?"
    assert line(vault, "net_capital_gain_or_loss", swap) == ("-2000.00", "-2000.00")
    assert line(vault, "agi", "Is the transfer taxable?") == ("288000.00", "288000.00")
    assert line(vault, "agi") == ("282000.00", "282000.00")


def test_payments_and_due_dates(vault):
    inputs(
        vault,
        "california_payment,2027-01-15,700,actual,Made up",
        "california_payment,2026-06-15,500,actual,Made up",
        "federal_payment,2026-04-15,1000,actual,Made up",
        prior_federal_tax="90000",
        prior_california_tax="90000",
    )
    run(vault, 2026)
    assert line(vault, "estimated_payments") == ("1000.00", "1200.00")
    rows = [row for row in report(vault, "tax_payments") if row["return"] == "california"]
    assert [(row["due_date"], row["paid"]) for row in rows] == [
        ("2026-04-15", "0.00"),
        ("2026-06-15", "500.00"),
        ("2026-09-15", "500.00"),
        ("2027-01-15", "1200.00"),
    ]


def test_a_partial_year_and_missing_figures_are_named(vault):
    payslips(vault, JUNE)
    inputs(
        vault,
        "prior_federal_tax,,,MISSING,Made up",
        prior_federal_tax="",
    )
    assert run(vault, 2026)[1:] == [
        "payslips: 1, the last 2026-06-12 (actual)",
        "PARTIAL YEAR: pay and withholding stop at the last payslip",
        "missing: prior_federal_tax",
    ]
    assert line(vault, "penalty_test_prior_year") == ("", "0.00")


def test_2027_has_no_california_result(vault):
    payslips(vault, JUNE.replace("2026", "2027"), year=2027)
    inputs(vault, year=2027)
    write(vault, "estimate_questions", QUESTIONS, year=2027)
    assert any(text.startswith("California not calculated") for text in run(vault, 2027))
    rows = {row["line"]: row for row in report(vault, year=2027)}
    assert rows["total_tax"]["federal"]
    assert rows["total_tax"]["california"] == rows["exemption_credit"]["california"] == ""
    assert {row["return"] for row in report(vault, "tax_payments", 2027)} == {"federal"}


@pytest.mark.parametrize(
    ("rows", "message"),
    [
        ([], "payslips.csv: no rows"),
        ([JUNE + ",extra"], "row 1: expected 10 columns"),
        ([JUNE.replace("2026-06-12", "6/12/2026")], "row 1: cannot read pay_date"),
        ([JUNE.replace("2026-06-12", "2026-06-31")], "row 1: cannot read pay_date"),
        ([JUNE.replace("2026", "2025")], "row 1: pay_date is not in the tax year"),
        ([JUNE.replace("actual", "final")], "row 1: status must be"),
        ([JUNE.replace("Made-up payslip", " ")], "row 1: source is blank"),
        ([JUNE.replace("100000", '"100,000"')], "row 1: cannot read gross_ytd"),
        ([JUNE.replace("15000", "")], "row 1: cannot read federal_withheld_ytd"),
        ([JUNE.replace("15000", "-15000")], "row 1: federal_withheld_ytd is negative"),
        ([JUNE, JUNE], "row 2: pay_date is not after"),
        ([SEPTEMBER, JUNE], "row 2: pay_date is not after"),
        ([JUNE, SEPTEMBER.replace("12000", "5000")], "row 2: california_withheld_ytd is lower"),
        ([JUNE.replace("actual", "ESTIMATE"), SEPTEMBER], "row 2: an actual row is below"),
        ([JUNE.replace("15000", "85000")], "row 1: the deductions and withholding are more"),
        ([JUNE.replace("1421", "1423")], "row 1: medicare_withheld_ytd does not fit"),
        ([JUNE.replace("1300", "1302")], "row 1: sdi_withheld_ytd is more"),
    ],
)
def test_bad_payslip_rows_are_rejected(vault, rows, message):
    payslips(vault, *rows)
    stopped(vault, message)


@pytest.mark.parametrize(
    ("changes", "extra", "message"),
    [
        ({"interest": ""}, [], "no row for interest"),
        ({"interest": "-1"}, [], "amount is negative"),
        ({"interest": "1e3"}, [], "cannot read amount"),
        ({"qualified_dividends": "3000.01"}, [], "qualified_dividends is more than"),
        ({}, ["bonus,,1,actual,Made up"], "name is not a known input"),
        ({}, ["interest,,1,actual,Made up"], "interest is there twice"),
        ({"interest": ""}, ["interest,2026-01-01,1,actual,Made up"], "only payments have a date"),
        ({"interest": ""}, ["interest,,,MISSING,Made up"], "status must be"),
        (
            {"prior_federal_tax": ""},
            ["prior_federal_tax,,5,MISSING,Made up"],
            "a MISSING row has an amount",
        ),
        ({}, ["federal_payment,,1,actual,Made up"], "cannot read date"),
        ({}, ["federal_payment,2025-12-31,1,actual,Made up"], "outside the year's payment dates"),
        ({}, ["federal_payment,2027-01-16,1,actual,Made up"], "outside the year's payment dates"),
    ],
)
def test_bad_inputs_are_rejected(vault, changes, extra, message):
    inputs(vault, *extra, **changes)
    stopped(vault, message)


@pytest.mark.parametrize(
    ("row", "message"),
    [
        ("as entered,interest,1,Made up", "question needs another name"),
        ("Q,prior_federal_tax,1,Made up", "not an input that can change"),
        ("Q,interest,-4001,Made up", "makes interest negative"),
        ("Q,qualified_dividends,3001,Made up", "qualified_dividends more than"),
        (",interest,1,Made up", "question is blank"),
    ],
)
def test_bad_questions_are_rejected(vault, row, message):
    write(vault, "estimate_questions", QUESTIONS, row)
    stopped(vault, message)


def test_files_must_exist_and_have_the_right_columns(vault):
    folder = vault / "tax" / "2026"
    write(vault, "estimate_questions", "question,name")
    stopped(vault, "the columns must be question,name,change,source")
    (folder / "estimate_questions.csv").write_bytes(b"")
    stopped(vault, "the columns must be")
    (folder / "estimate_questions.csv").write_bytes(b"\xff")
    stopped(vault, "not a readable CSV")
    (folder / "estimate_questions.csv").unlink()
    stopped(vault, "estimate_questions.csv: not found")


def test_the_command(vault, capsys):
    assert main(["2026"]) == 0
    assert "278000" not in capsys.readouterr().out
    assert main([]) == main(["26"]) == 2
    assert main(["2031"]) == 1
    assert "no tax rules for 2031" in capsys.readouterr().err


def test_errors_do_not_show_values(vault, capsys):
    payslips(vault, JUNE.replace("15000", "85000"))
    assert main(["2026"]) == 1
    error = capsys.readouterr().err
    assert "reports unchanged" in error
    assert "85000" not in error


def test_every_rules_file_is_registered():
    folder = module.Path(module.rules_2026.__file__).parent
    years = {int(path.stem.removeprefix("rules_")) for path in folder.glob("rules_*.py")}
    assert module.RULES.keys() == years
