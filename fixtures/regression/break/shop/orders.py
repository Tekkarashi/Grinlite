"""Order totals."""

from decimal import Decimal

from .pricing import line_total
from .shipping import shipping_cost

OrderLine = tuple[int, str]  # (quantity, unit price as a string)


def order_total(lines: list[OrderLine]) -> Decimal:
    """Sum of the discounted lines plus shipping."""
    subtotal = sum((line_total(quantity, price) for quantity, price in lines), Decimal("0.00"))
    return subtotal + shipping_cost(subtotal)
