"""Project net worth from a set of balances and yearly rates. Every result is an estimate.

`project` walks from the starting day to the last one, a month at a time, and stops on every day
that matters in between: a goal's date, a tax payment or a vest. In each step:
- cash, investments, retirement and employer stock each grow at their own yearly rate
- take-home pay comes in and spending goes out, in equal parts for each day of the year. They
  rise once a year, on January 1 after the starting year
- pre-tax 401k contributions go to retirement, the same amount every year
- a vest adds shares, at the starting price moved by the employer stock rate
- a tax payment leaves cash on its day, and a refund adds to it

When cash runs out, the shortfall comes from investments, then from employer stock. No tax is
taken on that sale or on any growth. Card debt stays as it is.

Each amount is rounded to the cent when it is calculated, so the lines add up exactly and the same
inputs always give the same result.
"""

from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

ZERO, ONE = Decimal(0), Decimal(1)
_CENT = Decimal("0.01")
Dated = tuple[tuple[date, Decimal], ...]


@dataclass(frozen=True)
class Rates:
    """Yearly changes for one case, as fractions: 0.05 is 5 %."""

    cash: Decimal
    stocks: Decimal  # taxable investments and retirement
    employer: Decimal
    pay: Decimal
    spending: Decimal


@dataclass(frozen=True)
class Start:
    """Balances at the end of `day`, and yearly amounts as they were in the year before it."""

    day: date
    cash: Decimal = ZERO
    investments: Decimal = ZERO
    employer: Decimal = ZERO
    retirement: Decimal = ZERO
    debt: Decimal = ZERO  # negative
    pay: Decimal = ZERO  # after tax and 401k
    spending: Decimal = ZERO
    contributions: Decimal = ZERO  # pre-tax 401k
    taxes: Dated = ()  # positive when tax is owed
    vests: Dated = ()  # value after withholding, at the price on `day`


@dataclass(frozen=True)
class Point:
    """One day. The lines are running totals since the start, and add up to `total`."""

    day: date
    total: Decimal
    start: Decimal
    growth: Decimal = ZERO
    pay: Decimal = ZERO
    spending: Decimal = ZERO  # negative
    contributions: Decimal = ZERO
    vests: Decimal = ZERO
    taxes: Decimal = ZERO  # negative when paid
    sold: Decimal = ZERO  # investments turned into cash. Moves money, so it is in no total.


def cents(amount: Decimal) -> Decimal:
    return amount.quantize(_CENT, ROUND_HALF_UP)


def month_ends(after: date, end: date) -> list[date]:
    """Return the last day of each month after *after*, up to *end*."""
    days = []
    day = after
    while True:
        inside_next = (day + timedelta(days=1)).replace(day=1) + timedelta(days=31)
        day = inside_next.replace(day=1) - timedelta(days=1)
        if day > end:
            return days
        if day > after:
            days.append(day)


def _on(rows: Dated, day: date) -> Decimal:
    return sum((amount for when, amount in rows if when == day), ZERO)


def project(start: Start, rates: Rates, end: date, stops: tuple[date, ...] = ()) -> list[Point]:
    """Return a point for every month end and every stop after the start, up to *end*."""
    dated = {when for when, _ in (*start.taxes, *start.vests)}
    days = {d for d in {*stops, *dated, end} if start.day < d <= end}
    cash, investments = start.cash, start.investments
    employer, retirement = start.employer, start.retirement
    first = cash + investments + employer + retirement + start.debt
    point = Point(start.day, first, first)
    price = ONE  # of employer stock, against the starting day
    points = []
    for day in sorted(days | set(month_ends(start.day, end))):
        # December 31 is always a stop, so a step never crosses into another year.
        year = date(day.year, 12, 31) - date(day.year - 1, 12, 31)
        part = Decimal((day - point.day).days) / year.days
        raises = day.year - start.day.year

        def grown(balance: Decimal, rate: Decimal, part: Decimal = part) -> Decimal:
            return cents(max(balance, ZERO) * ((ONE + rate) ** part - ONE))

        growth = (
            grown(cash, rates.cash),
            grown(investments, rates.stocks),
            grown(retirement, rates.stocks),
            grown(employer, rates.employer),
        )
        price *= (ONE + rates.employer) ** part
        pay = cents(start.pay * (ONE + rates.pay) ** raises * part)
        spending = cents(start.spending * (ONE + rates.spending) ** raises * part)
        contributions = cents(start.contributions * part)
        vests = cents(_on(start.vests, day) * price)
        tax = _on(start.taxes, day)

        cash += growth[0] + pay - spending - tax
        investments += growth[1]
        retirement += growth[2] + contributions
        employer += growth[3] + vests
        from_investments = min(max(-cash, ZERO), max(investments, ZERO))
        from_employer = min(max(-cash - from_investments, ZERO), max(employer, ZERO))
        investments -= from_investments
        employer -= from_employer
        cash += from_investments + from_employer

        point = replace(
            point,
            day=day,
            total=cash + investments + employer + retirement + start.debt,
            growth=point.growth + sum(growth, ZERO),
            pay=point.pay + pay,
            spending=point.spending - spending,
            contributions=point.contributions + contributions,
            vests=point.vests + vests,
            taxes=point.taxes - tax,
            sold=point.sold + from_investments + from_employer,
        )
        points.append(point)
    return points
