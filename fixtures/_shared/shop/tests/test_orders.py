from decimal import Decimal

from shop.orders import order_total
from shop.shipping import shipping_cost


def test_small_order_pays_shipping():
    assert order_total([(2, "5.00")]) == Decimal("14.99")


def test_free_shipping_from_fifty():
    assert shipping_cost(Decimal("50.00")) == Decimal("0.00")
    assert order_total([(6, "10.00")]) == Decimal("60.00")


def test_bulk_order_total():
    # 50 units at 1.00 get 10% off: 45.00, below the free-shipping threshold.
    assert order_total([(50, "1.00")]) == Decimal("49.99")
