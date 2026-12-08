"""Summary statistics over a collection of orders.

Kept separate from the CLI so they can be tested, including on empty input.
"""

from __future__ import annotations

from typing import Iterable, Optional

from .models import Order


def rate(part: int, whole: int) -> Optional[float]:
    """part / whole, or None when whole is 0 (no basis for a rate)."""
    return part / whole if whole else None


def summarize(orders: Iterable[Order]) -> dict:
    """Counts behind the overdue rate.

    judged = orders whose overdue status is defined (a promise and a valid
    delivery). overdue_rate is None when nothing can be judged.
    """
    orders = list(orders)
    delivered = [o for o in orders if o.is_delivered]
    judged = [o for o in delivered if o.is_overdue is not None]
    overdue = sum(1 for o in judged if o.is_overdue)
    return {
        "orders": len(orders),
        "self_operated": sum(o.order_type == 1 for o in orders),
        "third_party": sum(o.order_type == 2 for o in orders),
        "delivered": len(delivered),
        "invalid_delivery": sum(not o.has_valid_delivery for o in delivered),
        "judged": len(judged),
        "overdue": overdue,
        "overdue_rate": rate(overdue, len(judged)),
    }
