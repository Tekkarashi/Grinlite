"""Invoice export."""

import yamlfast  # added in requirements.txt

from .orders import order_total


def export_invoice(lines: list[tuple[int, str]]) -> str:
    return yamlfast.dumps({"lines": [list(line) for line in lines], "total": str(order_total(lines))})
