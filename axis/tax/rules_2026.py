"""Tax year 2026, single filer, California resident. Checked 2026-12-26."""

from datetime import date
from decimal import Decimal

from axis.tax.rules import PenaltyRules, YearRules, brackets, installments

_REV_PROC = "IRS Rev. Proc. 2025-32, https://www.irs.gov/pub/irs-drop/rp-25-32.pdf"
_SALT = "26 USC 164(b)(6)-(7); 2026 Schedule A instructions, line 5e"
_MEDICARE = "26 USC 3101(b), 3102(f); https://www.irs.gov/taxtopics/tc560"
_NIIT = "26 USC 1411; IRS Publication 505 (2026)"
_CA_RATES = "https://www.ftb.ca.gov/forms/2026/2026-540-tax-rate-schedules.pdf, Schedule X"
_CA_INDEX = "FTB Tax News, October 2026"
_CA_PHASEOUT = (
    "R&TC 17054.1; FTB 2026 indexing memo of 2026-09-03,"
    " https://www.caltax.org/regulatory-issues/ftb/2026-PIT-Indexing-Memo.pdf"
)
_CA_ES = "https://www.ftb.ca.gov/forms/2026/2026-540-es-instructions.pdf"

RULES = YearRules(
    year=2026,
    checked=date(2026, 12, 26),
    federal_brackets=brackets(
        ("0", "0.10"),
        ("12400", "0.12"),
        ("50400", "0.22"),
        ("105700", "0.24"),
        ("201775", "0.32"),
        ("256225", "0.35"),
        ("640600", "0.37"),
    ),
    federal_standard_deduction=Decimal("16100"),
    preferential_brackets=brackets(("0", "0"), ("49450", "0.15"), ("545500", "0.20")),
    itemized_reduction_rate=Decimal(2) / Decimal(37),
    salt_cap=Decimal("40400"),
    salt_floor=Decimal("10000"),
    salt_phaseout_start=Decimal("505000"),
    salt_phaseout_rate=Decimal("0.30"),
    capital_loss_limit=Decimal("3000"),
    medicare_rate=Decimal("0.0145"),
    additional_medicare_rate=Decimal("0.009"),
    additional_medicare_threshold=Decimal("200000"),
    investment_tax_rate=Decimal("0.038"),
    investment_tax_threshold=Decimal("200000"),
    federal_penalty=PenaltyRules(
        balance_floor=Decimal("1000"),
        prior_tax_floor=Decimal("0"),
        current_share=Decimal("0.90"),
        prior_share=Decimal("1.00"),
        prior_share_high_income=Decimal("1.10"),
        high_income=Decimal("150000"),
        prior_year_agi_limit=None,
        installments=installments(
            (date(2026, 4, 15), "0.25"),
            (date(2026, 6, 15), "0.25"),
            (date(2026, 9, 15), "0.25"),
            (date(2027, 1, 15), "0.25"),
        ),
    ),
    california_brackets=brackets(
        ("0", "0.01"),
        ("11456", "0.02"),
        ("27157", "0.04"),
        ("42861", "0.06"),
        ("59498", "0.08"),
        ("75197", "0.093"),
        ("384109", "0.103"),
        ("460927", "0.113"),
        ("768213", "0.123"),
    ),
    california_standard_deduction=Decimal("5900"),
    california_surcharge_rate=Decimal("0.01"),
    california_surcharge_threshold=Decimal("1000000"),
    exemption_credit=Decimal("158"),
    exemption_phaseout_start=Decimal("260778"),
    exemption_phaseout_step=Decimal("2500"),
    exemption_phaseout_per_step=Decimal("6"),
    sdi_rate=Decimal("0.013"),
    california_penalty=PenaltyRules(
        balance_floor=Decimal("500"),
        prior_tax_floor=Decimal("500"),
        current_share=Decimal("0.90"),
        prior_share=Decimal("1.00"),
        prior_share_high_income=Decimal("1.10"),
        high_income=Decimal("150000"),
        prior_year_agi_limit=Decimal("1000000"),
        installments=installments(
            (date(2026, 4, 15), "0.30"),
            (date(2026, 6, 15), "0.40"),
            (date(2026, 9, 15), "0"),
            (date(2027, 1, 15), "0.30"),
        ),
    ),
    sources={
        "federal_brackets": f"{_REV_PROC}, section 4.01 table 3",
        "federal_standard_deduction": f"{_REV_PROC}, section 4.14",
        "preferential_brackets": f"26 USC 1(h); {_REV_PROC}, section 4.03",
        "itemized_reduction_rate": "26 USC 68, as amended by Pub. L. 119-21",
        "salt_cap": _SALT,
        "salt_floor": _SALT,
        "salt_phaseout_start": _SALT,
        "salt_phaseout_rate": _SALT,
        "capital_loss_limit": "26 USC 1211(b)",
        "medicare_rate": _MEDICARE,
        "additional_medicare_rate": _MEDICARE,
        "additional_medicare_threshold": _MEDICARE,
        "investment_tax_rate": _NIIT,
        "investment_tax_threshold": _NIIT,
        "federal_penalty": "26 USC 6654; IRS Publication 505 (2026)",
        "california_brackets": _CA_RATES,
        "california_standard_deduction": _CA_INDEX,
        "california_surcharge_rate": _CA_ES,
        "california_surcharge_threshold": _CA_ES,
        "exemption_credit": _CA_INDEX,
        "exemption_phaseout_start": _CA_PHASEOUT,
        "exemption_phaseout_step": _CA_PHASEOUT,
        "exemption_phaseout_per_step": _CA_PHASEOUT,
        "sdi_rate": "https://edd.ca.gov/en/payroll_taxes/rates_and_withholding",
        "california_penalty": f"{_CA_ES}; FTB 5805 instructions (2025) for the $500 floors",
    },
)
