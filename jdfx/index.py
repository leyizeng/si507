"""Indexes over orders: the central data-structure decision of the project.

Chosen structure: a list of orders sorted by order_time, queried with binary
search (``bisect``). Alternative: a linear scan over all orders.

    operation                    sorted index           linear scan
    build                        O(n log n) once        none
    orders in [start, end)       O(log n + k)           O(n)

k is the number of orders inside the window, not the number that end up
overdue: overdue() first takes the whole window, then checks each order.
Worst case: a window covering every order makes k = n, and both are O(n).
The index only pays off when k is much smaller than n (one day is about
1/31 of the month).

Exact lookups by order_id use a dict (O(1)); a sorted list cannot do that
better than O(n) without a second key. Range queries by time are the reverse:
a dict keyed by order_id has no notion of order, so it must scan everything.
That is why the system keeps both.

All time windows are half-open: start <= order_time < end. A query for
"March 8" is therefore [2018-03-08 00:00, 2018-03-09 00:00), and an order
placed at 23:59:59 on March 8 is included exactly once.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import defaultdict
from datetime import datetime
from typing import Dict, Iterable, List, Optional

from .models import Order


class TimeIndex:
    """Orders sorted by order_time, supporting fast half-open range queries.

    Invariant: ``self._times[i] == self._orders[i].order_time`` and
    ``self._times`` is non-decreasing.
    """

    def __init__(self, orders: Iterable[Order]):
        self._orders: List[Order] = sorted(orders, key=lambda o: o.order_time)
        self._times: List[datetime] = [o.order_time for o in self._orders]

    def __len__(self) -> int:
        return len(self._orders)

    def range(self, start: datetime, end: datetime) -> List[Order]:
        """Orders with start <= order_time < end, in time order. O(log n + k)."""
        if end <= start:
            return []
        lo = bisect_left(self._times, start)
        hi = bisect_left(self._times, end)
        return self._orders[lo:hi]


def linear_range(orders: Iterable[Order], start: datetime, end: datetime) -> List[Order]:
    """Baseline for TimeIndex.range: check every order, in input order. O(n).

    Results are not sorted, so the scan stays O(n); compare results with
    TimeIndex as sets of order IDs. Used by the tests as the source of truth
    and by the benchmark.
    """
    return [o for o in orders if start <= o.order_time < end]


class OrderStore:
    """All indexes the interface needs, built once from a list of orders.

    - by_id:        order_id -> Order                 (exact lookup, O(1))
    - by_time:      TimeIndex over all orders        (time windows)
    - by_warehouse: dc_ori -> TimeIndex              (warehouse + time window)
    """

    def __init__(self, orders: Iterable[Order]):
        orders = list(orders)
        self.by_id: Dict[str, Order] = {o.order_id: o for o in orders}
        self.by_time = TimeIndex(orders)
        grouped: Dict[int, List[Order]] = defaultdict(list)
        for o in orders:
            grouped[o.dc_ori].append(o)
        self.by_warehouse: Dict[int, TimeIndex] = {
            dc: TimeIndex(group) for dc, group in grouped.items()
        }

    def __len__(self) -> int:
        return len(self.by_id)

    def get(self, order_id: str) -> Optional[Order]:
        return self.by_id.get(order_id)

    def window(self, start: datetime, end: datetime, dc: Optional[int] = None) -> List[Order]:
        """Orders placed in [start, end), optionally only from warehouse ``dc``."""
        if dc is None:
            return self.by_time.range(start, end)
        index = self.by_warehouse.get(dc)
        return index.range(start, end) if index else []

    def overdue(self, start: datetime, end: datetime, dc: Optional[int] = None) -> List[Order]:
        """Overdue orders placed in [start, end)."""
        return [o for o in self.window(start, end, dc) if o.is_overdue]

    def overdue_by_warehouse(self, start: datetime, end: datetime) -> Dict[int, int]:
        """Number of overdue orders per warehouse in [start, end).

        O(W log m + k) for W warehouses. Consistency contract: the values sum
        to len(self.overdue(start, end)).
        """
        counts = {
            dc: sum(1 for o in index.range(start, end) if o.is_overdue)
            for dc, index in self.by_warehouse.items()
        }
        return {dc: n for dc, n in counts.items() if n}
