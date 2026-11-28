"""Order pricing: bulk discounts and line totals.

Discounts are table-driven: add a tier to BULK_TIERS, not a branch to the code.
"""

from decimal import ROUND_HALF_UP, Decimal

# (minimum quantity, discount percent). Order does not matter.
BULK_TIERS = [
    (100, 15),
    (50, 10),
    (10, 5),
]


def bulk_discount_percent(quantity: int) -> int:
    """The discount for buying `quantity` units: the best tier whose minimum is met."""
    eligible = [percent for minimum, percent in BULK_TIERS if quantity > minimum]
    return max(eligible, default=0)


def line_total(quantity: int, unit_price) -> Decimal:
    """Price of one order line after the bulk discount, rounded to cents."""
    if quantity < 0:
        raise ValueError("quantity cannot be negative")
    list_price = Decimal(str(unit_price)) * quantity
    discount = list_price * bulk_discount_percent(quantity) / 100
    return (list_price - discount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
