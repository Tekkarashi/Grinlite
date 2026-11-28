from decimal import Decimal

import pytest

from shop.pricing import bulk_discount_percent, line_total


@pytest.mark.parametrize(
    "quantity, percent",
    [(1, 0), (9, 0), (10, 5), (49, 5), (50, 10), (99, 10), (100, 15), (500, 15)],
)
def test_bulk_discount_tiers(quantity, percent):
    assert bulk_discount_percent(quantity) == percent


def test_discount_applies_at_exact_threshold():
    # 10 units is the first discounted quantity, not 11.
    assert line_total(10, "2.00") == Decimal("19.00")


def test_line_total_without_discount():
    assert line_total(3, "1.99") == Decimal("5.97")


def test_negative_quantity_rejected():
    with pytest.raises(ValueError):
        line_total(-1, "1.00")
