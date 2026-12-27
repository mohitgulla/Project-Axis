"""Calculate the federal and California tax estimate from one set of inputs.

For a single filer living in California all year. Not covered: alternative minimum tax, itemized
deductions other than state income tax, tax credits other than California's exemption credit,
income that California taxes differently (such as US Treasury interest), special rates on
collectibles, annualized installments, and the larger loss carryover of a year with no taxable
income.

Every result is an estimate. Each tax is rounded to the cent when it is calculated, so the
totals add up exactly.
"""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal

from axis.tax.rules import Brackets, PenaltyRules, YearRules

ZERO = Decimal(0)
CENT = Decimal("0.01")
Payments = tuple[tuple[date, Decimal], ...]


def cents(amount: Decimal) -> Decimal:
    return amount.quantize(CENT, ROUND_HALF_UP)


@dataclass(frozen=True)
class Inputs:
    """One year's figures. Losses are negative; carryovers and withholding are positive."""

    # Payslip, year to date
    gross_pay: Decimal = ZERO
    pretax_401k: Decimal = ZERO
    pretax_benefits: Decimal = ZERO
    federal_withheld: Decimal = ZERO
    medicare_withheld: Decimal = ZERO
    california_withheld: Decimal = ZERO
    sdi_withheld: Decimal = ZERO
    # Everything else
    interest: Decimal = ZERO
    ordinary_dividends: Decimal = ZERO  # includes the qualified ones
    qualified_dividends: Decimal = ZERO
    short_term_gain: Decimal = ZERO  # before carryover
    long_term_gain: Decimal = ZERO
    short_term_carryover: Decimal = ZERO  # losses from the year before
    long_term_carryover: Decimal = ZERO
    other_income: Decimal = ZERO  # not wages and not investment income
    earlier_state_tax_paid: Decimal = ZERO  # paid this year for an earlier year
    federal_payments: Payments = ()
    california_payments: Payments = ()
    # Last year's return. None when not known.
    prior_federal_tax: Decimal | None = None
    prior_federal_agi: Decimal | None = None
    prior_california_tax: Decimal | None = None
    prior_california_agi: Decimal | None = None


@dataclass(frozen=True)
class CapitalResult:
    net: Decimal  # after carryover, before the yearly loss limit
    in_income: Decimal  # the gain, or the loss allowed this year
    preferential: Decimal  # the part of a gain taxed at long-term rates
    short_term_carryover: Decimal  # to next year
    long_term_carryover: Decimal


@dataclass(frozen=True)
class Installment:
    """Totals up to one due date."""

    due: date
    required: Decimal
    withheld: Decimal
    paid: Decimal
    short: Decimal


@dataclass(frozen=True)
class PenaltyCheck:
    current_year_test: Decimal
    prior_year_test: Decimal | None  # None when last year's tax cannot be used
    required: Decimal
    still_to_pay: Decimal
    installments: tuple[Installment, ...]


@dataclass(frozen=True)
class Return:
    """One return: federal or California. The taxes that do not apply stay zero."""

    agi: Decimal
    deduction: Decimal
    taxable_income: Decimal
    income_tax: Decimal  # after the exemption credit
    total_tax: Decimal
    withheld: Decimal
    paid: Decimal  # estimated payments
    balance: Decimal  # positive when tax is owed
    penalty: PenaltyCheck
    itemized: bool = False
    additional_medicare: Decimal = ZERO
    investment_tax: Decimal = ZERO
    exemption_credit: Decimal = ZERO
    surcharge: Decimal = ZERO


@dataclass(frozen=True)
class Estimate:
    year: int
    wages: Decimal  # W-2 box 1
    medicare_wages: Decimal
    capital: CapitalResult
    federal: Return
    california: Return | None  # None when a California value is not published
    missing: tuple[str, ...]


def bracket_tax(income: Decimal, brackets: Brackets) -> Decimal:
    """Tax each slice of income at its bracket's rate."""
    tax = ZERO
    ends = [start for start, _ in brackets[1:]] + [None]
    for (start, rate), end in zip(brackets, ends, strict=True):
        if income > start:
            tax += ((income if end is None else min(income, end)) - start) * rate
    return tax


def net_capital(inputs: Inputs, limit: Decimal) -> CapitalResult:
    """Net gains, losses and carryovers, as Schedule D and its carryover worksheet do."""
    short = inputs.short_term_gain - inputs.short_term_carryover
    long = inputs.long_term_gain - inputs.long_term_carryover
    net = short + long
    if net >= 0:
        return CapitalResult(net, net, min(max(long, ZERO), net), ZERO, ZERO)
    allowed = min(-net, limit)
    # The allowed loss uses up short-term losses first. A gain of one term offsets the other.
    short_loss, long_loss = max(-short, ZERO), max(-long, ZERO)
    left_for_long = max(allowed - short_loss, ZERO)
    return CapitalResult(
        net=net,
        in_income=-allowed,
        preferential=ZERO,
        short_term_carryover=max(short_loss - allowed - max(long, ZERO), ZERO),
        long_term_carryover=max(long_loss - left_for_long - max(short, ZERO), ZERO),
    )


def federal_deduction(agi: Decimal, state_tax: Decimal, rules: YearRules) -> tuple[Decimal, bool]:
    """Return the larger of the standard and the itemized deduction, and whether it is itemized."""
    over = max(agi - rules.salt_phaseout_start, ZERO)
    cap = max(rules.salt_cap - rules.salt_phaseout_rate * over, rules.salt_floor)
    itemized = min(state_tax, cap)
    top_bracket = rules.federal_brackets[-1][0]
    reducible = min(itemized, max(agi - top_bracket, ZERO))
    itemized = cents(itemized - rules.itemized_reduction_rate * reducible)
    if itemized > rules.federal_standard_deduction:
        return itemized, True
    return rules.federal_standard_deduction, False


def federal_income_tax(taxable: Decimal, preferential: Decimal, rules: YearRules) -> Decimal:
    """Tax ordinary income by bracket, and long-term gains and qualified dividends on top."""
    preferential = min(preferential, taxable)
    ordinary = taxable - preferential
    split = (
        bracket_tax(ordinary, rules.federal_brackets)
        + bracket_tax(taxable, rules.preferential_brackets)
        - bracket_tax(ordinary, rules.preferential_brackets)
    )
    return cents(min(split, bracket_tax(taxable, rules.federal_brackets)))


def exemption_credit(agi: Decimal, rules: YearRules) -> Decimal:
    """Shrink the credit for each step, or part of one, above the threshold."""
    over = max(agi - rules.exemption_phaseout_start, ZERO)
    steps = (over / rules.exemption_phaseout_step).to_integral_value(ROUND_CEILING)
    return max(rules.exemption_credit - steps * rules.exemption_phaseout_per_step, ZERO)


def check_penalty(
    rules: PenaltyRules,
    tax: Decimal,
    agi: Decimal,
    withheld: Decimal,
    payments: Payments,
    prior_tax: Decimal | None,
    prior_agi: Decimal | None,
) -> PenaltyCheck:
    """Compare the payments with the smallest total that avoids a penalty.

    Withholding counts as paid in step with the installments, whatever the pay dates were.
    When last year's AGI is not known, the high-income share applies, which is the safer one.
    """
    current = cents(tax * rules.current_share)
    limit = rules.prior_year_agi_limit
    prior = None
    if prior_tax is not None and (limit is None or agi < limit):
        high = prior_agi is None or prior_agi > rules.high_income
        prior = cents(prior_tax * (rules.prior_share_high_income if high else rules.prior_share))
    required = current if prior is None else min(current, prior)
    small_prior = prior_tax is not None and prior_tax < rules.prior_tax_floor
    if tax - withheld < rules.balance_floor or small_prior:
        required = ZERO
    rows = []
    share = ZERO
    for due, part in rules.installments:
        share += part
        needed, counted = cents(required * share), cents(withheld * share)
        paid = sum((amount for day, amount in payments if day <= due), ZERO)
        rows.append(Installment(due, needed, counted, paid, max(needed - counted - paid, ZERO)))
    return PenaltyCheck(current, prior, required, rows[-1].short, tuple(rows))


def _paid(payments: Payments) -> Decimal:
    return sum((amount for _, amount in payments), ZERO)


def _federal(
    inputs: Inputs, rules: YearRules, agi: Decimal, medicare_wages: Decimal, capital: CapitalResult
) -> Return:
    state_tax = (
        inputs.california_withheld
        + inputs.sdi_withheld
        + inputs.earlier_state_tax_paid
        # A payment made after New Year is deducted in the next year.
        + _paid(tuple(row for row in inputs.california_payments if row[0].year == rules.year))
    )
    deduction, itemized = federal_deduction(agi, state_tax, rules)
    taxable = max(agi - deduction, ZERO)
    income_tax = federal_income_tax(
        taxable, capital.preferential + inputs.qualified_dividends, rules
    )
    additional_medicare = cents(
        rules.additional_medicare_rate
        * max(medicare_wages - rules.additional_medicare_threshold, ZERO)
    )
    investment_income = inputs.interest + inputs.ordinary_dividends + capital.in_income
    investment_tax = cents(
        rules.investment_tax_rate
        * max(min(investment_income, agi - rules.investment_tax_threshold), ZERO)
    )
    total = income_tax + additional_medicare + investment_tax
    # Medicare withheld above the regular rate is Additional Medicare Tax (Form 8959).
    regular_medicare = cents(rules.medicare_rate * medicare_wages)
    withheld = inputs.federal_withheld + max(inputs.medicare_withheld - regular_medicare, ZERO)
    paid = _paid(inputs.federal_payments)
    return Return(
        agi=agi,
        deduction=deduction,
        itemized=itemized,
        taxable_income=taxable,
        income_tax=income_tax,
        additional_medicare=additional_medicare,
        investment_tax=investment_tax,
        total_tax=total,
        withheld=withheld,
        paid=paid,
        balance=total - withheld - paid,
        penalty=check_penalty(
            rules.federal_penalty,
            total,
            agi,
            withheld,
            inputs.federal_payments,
            inputs.prior_federal_tax,
            inputs.prior_federal_agi,
        ),
    )


def _california(inputs: Inputs, rules: YearRules, agi: Decimal) -> Return:
    # California does not allow a deduction for its own income tax or SDI.
    deduction = rules.california_standard_deduction
    taxable = max(agi - deduction, ZERO)
    credit = exemption_credit(agi, rules)
    income_tax = max(cents(bracket_tax(taxable, rules.california_brackets)) - credit, ZERO)
    surcharge = cents(
        rules.california_surcharge_rate * max(taxable - rules.california_surcharge_threshold, ZERO)
    )
    total = income_tax + surcharge
    paid = _paid(inputs.california_payments)
    return Return(
        agi=agi,
        deduction=deduction,
        taxable_income=taxable,
        exemption_credit=credit,
        income_tax=income_tax,
        surcharge=surcharge,
        total_tax=total,
        withheld=inputs.california_withheld,
        paid=paid,
        balance=total - inputs.california_withheld - paid,
        penalty=check_penalty(
            rules.california_penalty,
            total,
            agi,
            inputs.california_withheld,
            inputs.california_payments,
            inputs.prior_california_tax,
            inputs.prior_california_agi,
        ),
    )


def estimate(inputs: Inputs, rules: YearRules) -> Estimate:
    medicare_wages = inputs.gross_pay - inputs.pretax_benefits
    wages = medicare_wages - inputs.pretax_401k
    capital = net_capital(inputs, rules.capital_loss_limit)
    agi = (
        wages
        + inputs.interest
        + inputs.ordinary_dividends
        + capital.in_income
        + inputs.other_income
    )
    return Estimate(
        year=rules.year,
        wages=wages,
        medicare_wages=medicare_wages,
        capital=capital,
        federal=_federal(inputs, rules, agi, medicare_wages, capital),
        california=None if rules.missing else _california(inputs, rules, agi),
        missing=rules.missing,
    )
