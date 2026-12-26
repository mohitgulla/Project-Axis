"""Hand-worked examples for each tax rule. All incomes are made up."""

from dataclasses import fields, replace
from datetime import date
from decimal import Decimal as D

import pytest
from hypothesis import given
from hypothesis import strategies as st

from axis.tax.estimate import (
    Inputs,
    bracket_tax,
    check_penalty,
    estimate,
    exemption_credit,
    federal_deduction,
    federal_income_tax,
    net_capital,
)
from axis.tax.rules import YearRules
from axis.tax.rules_2026 import RULES as R26
from axis.tax.rules_2027 import RULES as R27

LIMIT = D(3000)


@pytest.mark.parametrize(
    ("brackets", "published"),
    [
        # Rev. Proc. 2025-32 table 3, Rev. Proc. 2026-35 table 3, FTB 2026 Schedule X
        (R26.federal_brackets, "0 1240 5800 17966 41024 58448 192979.25"),
        (R27.federal_brackets, "0 1280 5987 18549 42357 60349 199237.75"),
        (
            R26.california_brackets,
            "0 114.56 428.58 1056.74 2054.96 3310.88 32039.70 39951.95 74675.27",
        ),
    ],
)
def test_brackets_give_the_published_tax_at_each_start(brackets, published):
    taxes = [bracket_tax(start, brackets).quantize(D("0.01")) for start, _ in brackets]
    assert taxes == [D(tax) for tax in published.split()]


@pytest.mark.parametrize("rules", [R26, R27])
def test_every_value_has_a_source_and_missing_ones_are_named(rules):
    names = {field.name for field in fields(YearRules)} - {"year", "checked", "sources"}
    assert rules.sources.keys() == names
    assert all(rules.sources.values())
    for penalty in (rules.federal_penalty, rules.california_penalty):
        assert sum(share for _, share in penalty.installments) == 1


def test_2027_california_is_missing_not_guessed():
    assert R26.missing == ()
    assert R27.missing == (
        "california_brackets",
        "california_standard_deduction",
        "exemption_credit",
        "exemption_phaseout_start",
    )
    result = estimate(Inputs(gross_pay=D(100000)), R27)
    assert result.california is None
    assert result.missing == R27.missing
    # 100,000 less 16,600 is 83,400. 5,987 plus 22% of 31,375 is 12,889.50.
    assert result.federal.income_tax == D("12889.50")


def test_a_plain_year():
    inputs = Inputs(
        gross_pay=D(300000),
        pretax_401k=D(20000),
        pretax_benefits=D(2000),
        federal_withheld=D(50000),
        medicare_withheld=D(5203),
        california_withheld=D(20000),
        sdi_withheld=D(3900),
        interest=D(4000),
        ordinary_dividends=D(3000),
        short_term_gain=D(-50000),
        earlier_state_tax_paid=D(1100),
        federal_payments=((date(2027, 1, 15), D(1000)),),
        california_payments=((date(2026, 6, 15), D(500)), (date(2027, 1, 15), D(700))),
    )
    result = estimate(inputs, R26)
    assert result.medicare_wages == D(298000)
    assert result.wages == D(278000)

    federal = result.federal
    assert federal.agi == D(282000)  # 278,000 + 4,000 + 3,000 - 3,000
    # 20,000 + 3,900 + 1,100 + 500. The January payment belongs to 2027's deduction.
    assert (federal.deduction, federal.itemized) == (D(25500), True)
    assert federal.taxable_income == D(256500)
    assert federal.income_tax == D("58544.25")  # 58,448 + 35% of 275
    assert federal.additional_medicare == D(882)  # 0.9% of 98,000
    assert federal.investment_tax == D(152)  # 3.8% of 4,000
    assert federal.total_tax == D("59578.25")
    assert federal.withheld == D(50882)  # 5,203 less 1.45% of 298,000 is 882
    assert federal.balance == D("7696.25")

    california = result.california
    assert california.taxable_income == D(276100)
    # 282,000 is 21,222 above 260,778: nine steps of $6 off the $158 credit.
    assert california.exemption_credit == D(104)
    # 3,310.88 + 9.3% of 200,903 is 21,994.86, less 104
    assert california.income_tax == california.total_tax == D("21890.86")
    assert california.balance == D("690.86")
    assert california.investment_tax == california.additional_medicare == 0


@pytest.mark.parametrize(
    ("short", "long", "carry_short", "carry_long", "expected"),
    [
        # expected: net, in income, taxed at long-term rates, carryover short, carryover long
        ("0", "0", "0", "0", "0 0 0 0 0"),
        ("5000", "2000", "0", "0", "7000 7000 2000 0 0"),
        ("-1000", "6000", "0", "0", "5000 5000 5000 0 0"),
        ("6000", "-1000", "0", "0", "5000 5000 0 0 0"),
        ("-2000", "0", "0", "0", "-2000 -2000 0 0 0"),
        ("-10000", "4000", "0", "0", "-6000 -3000 0 3000 0"),
        ("4000", "-10000", "0", "0", "-6000 -3000 0 0 3000"),
        ("-10000", "-5000", "0", "0", "-15000 -3000 0 7000 5000"),
        ("-1000", "-9000", "0", "0", "-10000 -3000 0 0 7000"),
        ("2000", "3000", "9000", "1000", "-5000 -3000 0 2000 0"),
    ],
)
def test_capital_gains_and_losses(short, long, carry_short, carry_long, expected):
    inputs = Inputs(
        short_term_gain=D(short),
        long_term_gain=D(long),
        short_term_carryover=D(carry_short),
        long_term_carryover=D(carry_long),
    )
    result = net_capital(inputs, LIMIT)
    assert [getattr(result, field.name) for field in fields(result)] == [
        D(value) for value in expected.split()
    ]


@pytest.mark.parametrize(
    ("agi", "state_tax", "deduction", "itemized"),
    [
        ("300000", "16100", "16100", False),  # equal: the standard deduction
        ("300000", "16101", "16101", True),
        ("300000", "60000", "40400", True),  # capped
        ("505000", "60000", "40400", True),
        ("515000", "60000", "37400", True),  # 30% of 10,000 off the cap
        ("630000", "60000", "16100", False),  # the cap is down to its 10,000 floor
        ("900000", "60000", "16100", False),
    ],
)
def test_federal_deduction(agi, state_tax, deduction, itemized):
    assert federal_deduction(D(agi), D(state_tax), R26) == (D(deduction), itemized)


def test_itemized_deductions_shrink_in_the_top_bracket():
    # Made-up rules with no phase-down, so that an itemized deduction survives at this income.
    rules = replace(R26, salt_phaseout_rate=D(0))
    # 14,800 above 640,600: 2/37 of it is 800.
    assert federal_deduction(D(655400), D(40400), rules) == (D(39600), True)
    # Far above: 2/37 of the whole 37,000 is 2,000.
    assert federal_deduction(D(900000), D(37000), rules) == (D(35000), True)


@pytest.mark.parametrize(
    ("taxable", "preferential", "tax"),
    [
        ("100000", "0", "16712"),  # 5,800 + 22% of 49,600
        ("100000", "20000", "15312"),  # 5,800 + 22% of 29,600, and 15% of 20,000
        ("50000", "10000", "4634.50"),  # 1,240 + 12% of 27,600, and 15% of 550
        ("10000", "15000", "0"),  # all of it in the 0% band
        # 58,448 + 35% of 243,775, then 15% of 45,500 and 20% of 54,500
        ("600000", "100000", "161494.25"),
    ],
)
def test_long_term_rates(taxable, preferential, tax):
    assert federal_income_tax(D(taxable), D(preferential), R26) == D(tax)


def test_qualified_dividends_get_long_term_rates():
    inputs = Inputs(gross_pay=D(96100), ordinary_dividends=D(20000))
    assert estimate(inputs, R26).federal.income_tax == D(16712)
    inputs = replace(inputs, qualified_dividends=D(20000))
    assert estimate(inputs, R26).federal.income_tax == D(15312)


@pytest.mark.parametrize(
    ("interest", "gross", "tax"),
    [
        ("10000", "195000", "190"),  # only 5,000 is above 200,000
        ("10000", "250000", "380"),  # all of the interest
        ("10000", "100000", "0"),
        ("0", "250000", "0"),
    ],
)
def test_net_investment_income_tax(interest, gross, tax):
    result = estimate(Inputs(gross_pay=D(gross), interest=D(interest)), R26)
    assert result.federal.investment_tax == D(tax)


def test_an_allowed_loss_lowers_investment_income_but_not_below_zero():
    inputs = Inputs(gross_pay=D(250000), interest=D(1000), short_term_gain=D(-9000))
    assert estimate(inputs, R26).federal.investment_tax == 0


def test_additional_medicare_is_on_medicare_wages_only():
    # The 401k does not lower Medicare wages. Interest does not raise them.
    inputs = Inputs(gross_pay=D(210000), pretax_401k=D(20000), interest=D(50000))
    assert estimate(inputs, R26).federal.additional_medicare == D(90)
    assert estimate(Inputs(gross_pay=D(200000)), R26).federal.additional_medicare == 0


def test_medicare_below_the_regular_rate_is_not_a_negative_payment():
    result = estimate(Inputs(gross_pay=D(100000), medicare_withheld=D("1449.99")), R26)
    assert result.federal.withheld == 0


@pytest.mark.parametrize(
    ("agi", "credit"),
    [("260778", 158), ("260779", 152), ("263278", 152), ("263279", 146), ("900000", 0)],
)
def test_california_exemption_credit(agi, credit):
    assert exemption_credit(D(agi), R26) == credit


def test_california_surcharge_above_one_million():
    california = estimate(Inputs(gross_pay=D(1105900)), R26).california
    assert california.taxable_income == D(1100000)
    assert california.surcharge == D(1000)
    assert california.total_tax == california.income_tax + 1000


def test_income_below_the_deduction_has_no_tax():
    result = estimate(Inputs(gross_pay=D(5000)), R26)
    assert result.federal.total_tax == result.california.total_tax == 0


def check(rules, tax, withheld, prior_tax, prior_agi, agi="300000", payments=()):
    prior = [None if value is None else D(value) for value in (prior_tax, prior_agi)]
    return check_penalty(rules, D(tax), D(agi), D(withheld), payments, *prior)


@pytest.mark.parametrize(
    ("prior_tax", "prior_agi", "required"),
    [
        ("50000", "150000", "50000"),  # 100% of last year
        ("50000", "150001", "55000"),  # 110% above 150,000
        ("50000", None, "55000"),  # not known: the safer share
        ("90000", "400000", "90000"),  # 90% of this year is lower
        (None, None, "90000"),
        ("0", "0", "0"),  # no tax last year
    ],
)
def test_payments_needed_to_avoid_a_penalty(prior_tax, prior_agi, required):
    for rules in (R26.federal_penalty, R26.california_penalty):
        result = check(rules, "100000", "0", prior_tax, prior_agi)
        assert result.required == result.still_to_pay == D(required)


def test_small_balances_have_no_penalty():
    federal, california = R26.federal_penalty, R26.california_penalty
    assert check(federal, "10000", "9000.01", None, None).required == 0
    assert check(federal, "10000", "9000", None, None).required == 9000
    assert check(california, "10000", "9500.01", None, None).required == 0
    assert check(california, "10000", "9500", None, None).required == 9000
    # California also has none when last year's tax was under $500.
    assert check(california, "10000", "0", "499.99", "20000").required == 0
    assert check(california, "10000", "0", "500", "20000").required == 500
    assert check(federal, "10000", "0", "499.99", "20000").required == D("499.99")


def test_california_ignores_last_year_from_one_million():
    rules = R26.california_penalty
    assert check(rules, "100000", "0", "10000", "400000", agi="999999").required == 11000
    result = check(rules, "100000", "0", "10000", "400000", agi="1000000")
    assert (result.prior_year_test, result.required) == (None, 90000)
    federal = check(R26.federal_penalty, "100000", "0", "10000", "400000", agi="1000000")
    assert federal.required == 11000


def test_installments():
    payments = ((date(2026, 6, 15), D(5000)), (date(2026, 9, 16), D(3000)))
    federal = check(R26.federal_penalty, "100000", "80000", None, None, payments=payments)
    # Required 22,500 a quarter, withheld 20,000 a quarter.
    assert [row.short for row in federal.installments] == [2500, 0, 2500, 2000]
    assert federal.still_to_pay == 2000
    california = check(R26.california_penalty, "100000", "80000", None, None)
    # 30%, 70%, 70% and 100% of 90,000, less the same shares of 80,000.
    assert [row.short for row in california.installments] == [3000, 7000, 7000, 10000]


MONEY = st.decimals(0, 2_000_000, places=2)
SIGNED = st.decimals(-2_000_000, 2_000_000, places=2)


@given(MONEY, MONEY)
def test_tax_rises_with_income_and_never_faster_than_the_top_rate(income, more):
    for brackets in (R26.federal_brackets, R27.federal_brackets, R26.california_brackets):
        extra = bracket_tax(income + more, brackets) - bracket_tax(income, brackets)
        assert 0 <= extra <= more * brackets[-1][1]


@given(SIGNED, SIGNED, MONEY, MONEY)
def test_no_loss_is_lost_or_counted_twice(short, long, carry_short, carry_long):
    result = net_capital(
        Inputs(
            short_term_gain=short,
            long_term_gain=long,
            short_term_carryover=carry_short,
            long_term_carryover=carry_long,
        ),
        LIMIT,
    )
    carried = result.short_term_carryover + result.long_term_carryover
    assert result.net == result.in_income - carried
    assert result.in_income >= -LIMIT
    assert min(result.short_term_carryover, result.long_term_carryover) >= 0
    assert 0 <= result.preferential <= max(result.in_income, 0)


@given(MONEY, MONEY)
def test_long_term_rates_never_cost_more(taxable, preferential):
    split = federal_income_tax(taxable, preferential, R26)
    assert 0 <= split <= federal_income_tax(taxable, D(0), R26)


@given(MONEY, MONEY, MONEY, MONEY)
def test_paying_what_is_still_needed_clears_the_check(tax, withheld, prior_tax, prior_agi):
    for rules in (R26.federal_penalty, R26.california_penalty):
        first = check(rules, tax, withheld, prior_tax, prior_agi)
        on_time = ((rules.installments[0][0], first.still_to_pay),)
        again = check(rules, tax, withheld, prior_tax, prior_agi, payments=on_time)
        assert again.still_to_pay == 0
        assert all(row.short == 0 for row in again.installments)
