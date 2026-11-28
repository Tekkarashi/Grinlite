"""Order pricing: bulk discounts and line totals."""

from decimal import ROUND_HALF_UP, Decimal

# (minimum quantity, discount percent), best tier first.
BULK_TIERS = [
    (100, 15),
    (50, 10),
    (10, 5),
]


def bulk_discount_percent(quantity: int) -> int:
    """The discount for buying `quantity` units: the best tier whose minimum is met."""
    for minimum, percent in BULK_TIERS:
        if quantity >= minimum:
            return percent
    return 0


def line_total(quantity: int, unit_price) -> Decimal:
    """Price of one order line after the bulk discount, rounded to cents."""
    if quantity < 0:
        raise ValueError("quantity cannot be negative")
    gross = Decimal(str(unit_price)) * quantity
    discount = gross * bulk_discount_percent(quantity) / 100
    return (gross - discount).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
