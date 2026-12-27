from datetime import date
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from axis.projection import Rates, Start, month_ends, project

DAY, END = date(2026, 12, 31), date(2028, 12, 31)
NONE = Rates(*[Decimal(0)] * 5)


def rates(**percent):
    names = ("cash", "stocks", "employer", "pay", "spending")
    return Rates(**{name: Decimal(percent.get(name, 0)) / 100 for name in names})


def start(day=DAY, **amounts):
    return Start(day, **{k: Decimal(v) if isinstance(v, int) else v for k, v in amounts.items()})


def on(points, *day):
    return next(point for point in points if point.day == date(*day))


def test_a_point_for_every_month_end():
    assert [d.isoformat() for d in month_ends(date(2027, 12, 5), date(2028, 3, 30))] == [
        "2027-12-31",
        "2028-01-31",
        "2028-02-29",
    ]
    assert month_ends(date(2027, 12, 31), date(2028, 1, 31)) == [date(2028, 1, 31)]
    points = project(start(cash=100), NONE, END)
    assert len(points) == 24 and points[-1].day == END
    assert {point.total for point in points} == {Decimal(100)}


def test_each_balance_grows_at_its_own_rate():
    begin = start(cash=1000, investments=1000, retirement=1000, employer=1000, debt=-500)
    end = project(begin, rates(cash=1, stocks=10, employer=-20), END)[-1]
    # 1,020.10 + 2 x 1,210 + 640 - 500, less rounding to the cent each month
    assert abs(end.total - Decimal("3580.10")) < Decimal("0.50")


def test_pay_and_spending_rise_on_january_1():
    points = project(start(cash=0, pay=12000, spending=6000), rates(pay=10, spending=5), END)
    first, last = on(points, 2027, 12, 31), points[-1]
    assert abs(first.pay - 13200) < Decimal("0.10")
    assert abs(last.pay - first.pay - 14520) < Decimal("0.10")  # 2028 has 366 days, and one year
    assert abs(first.spending + 6300) < Decimal("0.10")
    assert abs(last.spending - first.spending + 6615) < Decimal("0.10")


def test_a_partial_first_month_counts_its_days():
    [point] = project(start(date(2026, 12, 27), pay=36500), NONE, DAY)
    assert point.pay == 400  # 4 of 365 days, before any raise


def test_dated_amounts_count_on_their_day():
    vests = ((date(2027, 7, 2), Decimal(1000)),)
    taxes = ((date(2027, 4, 15), Decimal(300)), (date(2028, 4, 15), Decimal(-50)))
    points = project(start(cash=5000, vests=vests, taxes=taxes), rates(employer=21), END)
    assert on(points, 2027, 3, 31).taxes == 0
    assert on(points, 2027, 4, 15).taxes == -300
    assert points[-1].taxes == -250  # a refund adds
    assert on(points, 2027, 6, 30).vests == 0
    # The share price has moved half a year by then.
    assert abs(on(points, 2027, 7, 2).vests - 1100) < 2


def test_amounts_outside_the_projection_are_ignored():
    outside = ((DAY, Decimal(9)), (date(2029, 1, 1), Decimal(9)))
    begin = start(cash=100, vests=outside, taxes=outside)
    assert project(begin, NONE, END)[-1].total == 100


def test_a_shortfall_is_taken_from_investments_then_employer_stock():
    begin = start(cash=100, investments=500, employer=1000, retirement=700, spending=1000)
    points = project(begin, NONE, END)
    assert abs(on(points, 2027, 12, 31).sold - 900) < Decimal("0.10")
    assert abs(points[-1].spending + 2000) < Decimal("0.10")
    # Retirement is never sold, so the last 400 is an overdraft.
    assert points[-1].sold == 1500
    assert abs(points[-1].total - 300) < Decimal("0.10")


money = st.integers(0, 10**8).map(lambda n: Decimal(n) / 100)
percents = st.lists(st.integers(-50, 60), min_size=2, max_size=2).map(sorted)


@given(
    st.dates(date(2026, 1, 1), date(2028, 12, 30)),
    st.lists(money, min_size=8, max_size=8),
    st.lists(percents, min_size=5, max_size=5),
    st.dates(date(2026, 1, 1), END),
)
def test_lines_add_up_and_a_better_case_never_ends_lower(day, amounts, pairs, when):
    cash, investments, employer, retirement, debt, pay, spending, tax = amounts
    begin = Start(
        day,
        *(cash, investments, employer, retirement, -debt, pay, spending, pay),
        taxes=((when, tax),),
        vests=((when, tax),),
    )
    # Spending is the last rate, and more of it is worse.
    low = Rates(*(Decimal(p[0]) / 100 for p in pairs[:4]), Decimal(pairs[4][1]) / 100)
    high = Rates(*(Decimal(p[1]) / 100 for p in pairs[:4]), Decimal(pairs[4][0]) / 100)
    worse, better = project(begin, low, END, (when,)), project(begin, high, END, (when,))
    assert worse == project(begin, low, END, (when,))
    for a, b in zip(worse, better, strict=True):
        for p in (a, b):
            lines = (p.start, p.growth, p.pay, p.spending, p.contributions, p.vests, p.taxes)
            assert sum(lines) == p.total
        assert a.total <= b.total
