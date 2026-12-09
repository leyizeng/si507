"""Data behind the Streamlit app, kept free of any UI code so it can be tested.

app.py only lays these results out on the page.
"""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Optional

from . import analysis
from .index import OrderStore, linear_range
from .models import Order
from .stats import rate, summarize

PEAK_THRESHOLD = 20_000  # orders per day; 4 days in March 2018 exceed it


def day_window(first: date, last: date) -> tuple:
    """Half-open datetime window covering whole days first..last inclusive."""
    start = datetime.combine(first, datetime.min.time())
    return start, start + timedelta(days=(last - first).days + 1)


def peak_days(orders: Iterable[Order], threshold: int = PEAK_THRESHOLD) -> List[date]:
    """Days with at least ``threshold`` orders, in date order."""
    per_day = Counter(o.order_time.date() for o in orders)
    return sorted(d for d, n in per_day.items() if n >= threshold)


def daily_overdue(orders: Iterable[Order]) -> List[dict]:
    """Per order date: orders judged, overdue, and the overdue rate."""
    judged: Dict[date, int] = defaultdict(int)
    late: Dict[date, int] = defaultdict(int)
    for o in orders:
        if o.is_overdue is None:
            continue
        d = o.order_time.date()
        judged[d] += 1
        late[d] += o.is_overdue
    return [{"date": d, "judged": judged[d], "overdue": late[d], "rate": rate(late[d], judged[d])}
            for d in sorted(judged)]


def headline(store: OrderStore) -> dict:
    """The one number per interaction mode shown on the home page."""
    orders = list(store.by_id.values())
    s = summarize(orders)
    peaks = set(peak_days(orders))
    peak_judged = [o for o in orders if o.is_overdue is not None and o.order_time.date() in peaks]
    att = analysis.attribute_overdue(orders)
    bench = analysis.network_stage_p50(orders)
    value = analysis.value_vs_delivery(orders)
    eps = [t["epsilon_squared"] for t in value["tests"].values()]
    judged = [o for o in orders if o.is_overdue is not None]
    value_bins = [{
        "amount_min": min(o.amount for o in b), "amount_max": max(o.amount for o in b),
        "late_rate": rate(sum(o.is_overdue for o in b), len(b)),
    } for b in analysis.value_bins(judged, 5) if b]
    return {
        "overdue_rate": s["overdue_rate"],
        "overdue": s["overdue"],
        "judged": s["judged"],
        "peak_days": sorted(peaks),
        "peak_overdue_rate": rate(sum(o.is_overdue for o in peak_judged), len(peak_judged)),
        "largest_excess_share": {k: rate(v, att["attributed"]) for k, v in att["largest_excess_counts"].items()},
        "stage_p50": bench,
        "value_effect_max": max(eps) if eps else None,
        "value_bins": value_bins,  # 5 equal-size bins by amount, cheapest first
    }


def filter_orders(store: OrderStore, first: date, last: date,
                  dc: Optional[int] = None, region: Optional[str] = None) -> List[Order]:
    """Orders placed on days first..last (inclusive), via the time index,
    optionally from one warehouse and of one shipping kind."""
    start, end = day_window(first, last)
    return analysis.filter_region(store.window(start, end, dc), region)


def overdue_table(orders: Iterable[Order], limit: int = 500) -> List[dict]:
    """Rows for the overdue-order table, latest deadline miss first."""
    late = [o for o in orders if o.is_overdue]
    late.sort(key=lambda o: o.delivered_time - o.promise_deadline, reverse=True)
    return [{
        "order_id": o.order_id,
        "ordered": o.order_time,
        "promise_days": o.promise_days,
        "deadline": o.promise_deadline,
        "delivered": o.delivered_time,
        "hours_late": (o.delivered_time - o.promise_deadline).total_seconds() / 3600,
        "warehouse": o.dc_ori,
        "destination": o.dc_des,
        "cross_region": analysis.is_cross_region(o),
    } for o in late[:limit]]


def order_detail(order: Order) -> dict:
    """Everything the order lookup shows about one order."""
    return {
        "order_id": order.order_id,
        "user_id": order.user_id,
        "type": "JD self-operated" if order.order_type == 1 else "third-party",
        "ordered": order.order_time,
        "amount": order.amount,
        "lines": [{"sku": l.sku_id, "quantity": l.quantity, "paid_per_unit": l.final_unit_price,
                   "gift": l.is_gift} for l in order.lines],
        "packages": [{"package": p.package_id, "ship_out": p.ship_out_time,
                      "at_station": p.arr_station_time, "delivered": p.arr_time}
                     for p in order.packages],
        "warehouse": order.dc_ori,
        "destination": order.dc_des,
        "promise_days": order.promise_days,
        "deadline": order.promise_deadline,
        "delivered": order.delivered_time,
        "overdue": order.is_overdue,
        "stages": order.stage_hours(),
    }


def time_query(store: OrderStore, first: date, last: date, repeats: int = 5) -> dict:
    """Wall-clock milliseconds for one window query: time index vs. linear scan.

    Both must return the same orders; ``same_result`` reports that check.
    """
    start, end = day_window(first, last)
    orders = list(store.by_id.values())

    def best_of(fn):
        best = float("inf")
        for _ in range(repeats):
            t0 = time.perf_counter()
            result = fn()
            best = min(best, time.perf_counter() - t0)
        return best * 1000, result

    index_ms, by_index = best_of(lambda: store.by_time.range(start, end))
    scan_ms, by_scan = best_of(lambda: linear_range(orders, start, end))
    return {
        "k": len(by_index), "n": len(orders),
        "index_ms": index_ms, "scan_ms": scan_ms,
        "same_result": {o.order_id for o in by_index} == {o.order_id for o in by_scan},
    }
