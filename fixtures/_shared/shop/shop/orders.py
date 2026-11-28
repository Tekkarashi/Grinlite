"""Order totals."""

from decimal import Decimal

from .pricing import line_total
from .shipping import shipping_cost


def order_total(lines: list[tuple[int, str]]) -> Decimal:
    """Sum of the discounted lines plus shipping. `lines` is [(quantity, unit_price), ...]."""
    subtotal = sum((line_total(q, p) for q, p in lines), Decimal("0.00"))
    return subtotal + shipping_cost(subtotal)
