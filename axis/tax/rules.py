"""The shape of one tax year's rules, for a single filer living in California all year.

Each year has its own file, `rules_<year>.py`, with the official source of every value. A value
that is not published yet is None and is listed in `missing`. It is never carried forward.
"""

from dataclasses import dataclass, fields
from datetime import date
from decimal import Decimal

# (start of the bracket, rate), lowest first
Brackets = tuple[tuple[Decimal, Decimal], ...]


@dataclass(frozen=True)
class PenaltyRules:
    """When the year's payments are enough to avoid an underpayment penalty."""

    balance_floor: Decimal  # no penalty when tax less withholding is below this
    prior_tax_floor: Decimal  # no penalty when last year's tax was below this
    current_share: Decimal  # share of this year's tax
    prior_share: Decimal  # share of last year's tax
    prior_share_high_income: Decimal  # the same, when last year's AGI was above `high_income`
    high_income: Decimal
    prior_year_agi_limit: Decimal | None  # from this AGI, last year's tax cannot be used
    installments: tuple[tuple[date, Decimal], ...]  # due date and share of the year's payment


@dataclass(frozen=True)
class YearRules:
    year: int
    checked: date  # when the values were compared with their sources
    sources: dict[str, str]  # one entry per field below, for a missing value too

    federal_brackets: Brackets
    federal_standard_deduction: Decimal
    preferential_brackets: Brackets  # long-term gains and qualified dividends
    itemized_reduction_rate: Decimal
    salt_cap: Decimal
    salt_floor: Decimal
    salt_phaseout_start: Decimal
    salt_phaseout_rate: Decimal
    capital_loss_limit: Decimal
    medicare_rate: Decimal
    additional_medicare_rate: Decimal
    additional_medicare_threshold: Decimal
    investment_tax_rate: Decimal
    investment_tax_threshold: Decimal
    federal_penalty: PenaltyRules

    california_brackets: Brackets | None
    california_standard_deduction: Decimal | None
    california_surcharge_rate: Decimal
    california_surcharge_threshold: Decimal
    exemption_credit: Decimal | None
    exemption_phaseout_start: Decimal | None
    exemption_phaseout_step: Decimal
    exemption_phaseout_per_step: Decimal
    sdi_rate: Decimal
    california_penalty: PenaltyRules

    @property
    def missing(self) -> tuple[str, ...]:
        """Name the values that are not published yet."""
        return tuple(field.name for field in fields(self) if getattr(self, field.name) is None)


def brackets(*rows: tuple[str, str]) -> Brackets:
    return tuple((Decimal(start), Decimal(rate)) for start, rate in rows)


def installments(*rows: tuple[date, str]) -> tuple[tuple[date, Decimal], ...]:
    return tuple((due, Decimal(share)) for due, share in rows)
