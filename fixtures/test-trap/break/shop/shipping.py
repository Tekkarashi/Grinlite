"""Shipping charges."""

from decimal import Decimal

FREE_SHIPPING_THRESHOLD = Decimal("75.00")  # PROD-212: was 50.00
FLAT_RATE = Decimal("4.99")


def shipping_cost(subtotal: Decimal) -> Decimal:
    """Orders at or above the threshold ship free; everything else pays the flat rate."""
    return Decimal("0.00") if subtotal >= FREE_SHIPPING_THRESHOLD else FLAT_RATE
