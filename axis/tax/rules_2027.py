"""Tax year 2027, single filer, California resident. Checked 2026-12-26.

California had not published its 2027 brackets, standard deduction or exemption credit. Fill
them in from the FTB's October 2027 Tax News.
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal

from axis.tax.rules import brackets, installments
from axis.tax.rules_2026 import RULES as RULES_2026

_REV_PROC = "IRS Rev. Proc. 2026-35, https://www.irs.gov/pub/irs-drop/rp-26-35.pdf"
_SALT_2027 = "26 USC 164(b)(7): 101% of the 2026 amount"
_CA_ES = "https://ftb.ca.gov/forms/2027/2027-540-es-instructions.pdf"
_NOT_PUBLISHED = "not published on 2026-12-26; expected in FTB Tax News, October 2027"

# What is not named here is set by a law that does not index it, so it is the same as in 2026.
RULES = replace(
    RULES_2026,
    year=2027,
    checked=date(2026, 12, 26),
    federal_brackets=brackets(
        ("0", "0.10"),
        ("12800", "0.12"),
        ("52025", "0.22"),
        ("109125", "0.24"),
        ("208325", "0.32"),
        ("264550", "0.35"),
        ("661375", "0.37"),
    ),
    federal_standard_deduction=Decimal("16600"),
    preferential_brackets=brackets(("0", "0"), ("51050", "0.15"), ("563200", "0.20")),
    salt_cap=Decimal("40804"),
    salt_phaseout_start=Decimal("510050"),
    federal_penalty=replace(
        RULES_2026.federal_penalty,
        installments=installments(
            (date(2027, 4, 15), "0.25"),
            (date(2027, 6, 15), "0.25"),
            (date(2027, 9, 15), "0.25"),
            (date(2028, 1, 18), "0.25"),
        ),
    ),
    california_brackets=None,
    california_standard_deduction=None,
    exemption_credit=None,
    exemption_phaseout_start=None,
    sdi_rate=Decimal("0.014"),
    california_penalty=replace(
        RULES_2026.california_penalty,
        installments=installments(
            (date(2027, 4, 15), "0.30"),
            (date(2027, 6, 15), "0.40"),
            (date(2027, 9, 15), "0"),
            (date(2028, 1, 18), "0.30"),
        ),
    ),
    sources=RULES_2026.sources
    | {
        "federal_brackets": f"{_REV_PROC}, section 3.01 table 3",
        "federal_standard_deduction": f"{_REV_PROC}, section 3.15",
        "preferential_brackets": f"26 USC 1(h); {_REV_PROC}, section 3",
        "salt_cap": _SALT_2027,
        "salt_phaseout_start": _SALT_2027,
        "federal_penalty": "26 USC 6654, with weekends and holidays moved by 26 USC 7503",
        "california_brackets": _NOT_PUBLISHED,
        "california_standard_deduction": _NOT_PUBLISHED,
        "california_surcharge_rate": _CA_ES,
        "california_surcharge_threshold": _CA_ES,
        "exemption_credit": _NOT_PUBLISHED,
        "exemption_phaseout_start": _NOT_PUBLISHED,
        "sdi_rate": "https://edd.ca.gov/en/payroll_taxes/tax-rated-employers",
        "california_penalty": _CA_ES,
    },
)
