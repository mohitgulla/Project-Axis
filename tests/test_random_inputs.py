"""Randomized tests: rules that must hold for any input, not only the examples we thought of."""

import re
from decimal import Decimal

from hypothesis import given
from hypothesis import strategies as st

from axis.activity import mask_long_numbers, parse_number

AMOUNTS = st.decimals(min_value=0, max_value=10**9, places=4)


@given(AMOUNTS, st.booleans(), st.booleans())
def test_amounts_are_read_exactly(amount, negative, commas):
    text = f"${amount:,f}" if commas else f"{amount:f}"
    value = parse_number(f"({text})" if negative else text)
    assert Decimal(value) == (-amount if negative else amount)
    assert parse_number(value.lstrip("-")) == value.lstrip("-")  # one spelling per amount


@given(st.text(alphabet="ab -#:.", max_size=8), st.integers(10**8, 10**17 - 1), st.text("ab -#:"))
def test_no_account_number_survives_masking(before, number, after):
    masked = mask_long_numbers(f"{before} {number}{after}")
    assert str(number) not in masked
    assert not re.search(r"[0-9]{7,}", masked)
