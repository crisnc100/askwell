"""Two fills agree only on the same values: integers compare exactly, while floats and
decimals still compare in the scorer's normal form (f2)."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from askwell.pipeline.service import rows_agree


def test_different_large_integers_do_not_agree() -> None:
    big = 2**53
    assert not rows_agree([(big,)], [(big + 1,)], ordered=True, row_cap=10)
    assert not rows_agree([(1, big)], [(1, big + 1)], ordered=False, row_cap=10)
    assert rows_agree([(big + 1,)], [(big + 1,)], ordered=True, row_cap=10)


def test_other_values_compare_as_before() -> None:
    assert rows_agree([(3,)], [(3.0,)], ordered=True, row_cap=10)
    assert rows_agree([(Decimal("2.50"),)], [(2.5,)], ordered=True, row_cap=10)
    assert rows_agree([(-0.0,)], [(0.0,)], ordered=True, row_cap=10)
    assert rows_agree([(True,)], [(1.0,)], ordered=True, row_cap=10)
    assert rows_agree(
        [(date(2026, 1, 2), None)], [(datetime(2026, 1, 2), None)], ordered=True, row_cap=10
    )
    assert not rows_agree([(0.1,)], [(0.2,)], ordered=True, row_cap=10)
    unordered = [(2, "b"), (1, "a"), (None, "c"), (1.5, "d")]
    assert rows_agree(unordered, list(reversed(unordered)), ordered=False, row_cap=10)
