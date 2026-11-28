"""Shipping charges."""

from decimal import Decimal

FREE_SHIPPING_THRESHOLD = Decimal("50.00")
FLAT_RATE = Decimal("4.99")


def shipping_cost(subtotal: Decimal) -> Decimal:
    """Free at or above FREE_SHIPPING_THRESHOLD, otherwise the flat rate."""
    return Decimal("0.00") if subtotal >= FREE_SHIPPING_THRESHOLD else FLAT_RATE
