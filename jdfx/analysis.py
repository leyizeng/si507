"""Stage analysis by warehouse, overdue attribution, and order value vs. delivery time.

Statistical choices (see SPEC.md):
    - Delivery times are heavily right-skewed, so warehouses are compared on
      percentiles (P50 = typical order, P90 = the slow tail), not means.
    - The benchmark for each stage is the network-wide P50 over all orders.
    - Overdue attribution is a heuristic: it names the stage with the largest
      excess duration in each late order, which is a diagnostic signal, not a
      proven cause (see attribute_overdue).
    - Every warehouse is ranked; those with fewer than ``min_n`` orders are
      flagged ``low_sample`` and left out of statistical comparisons.
    - Differences between groups are tested with Kruskal-Wallis (no normality
      assumption) and reported with an effect size, because with ~290k orders
      even a tiny difference is "significant".
"""

from __future__ import annotations

from collections import defaultdict
from typing import Dict, Iterable, List, Optional, Sequence

from scipy.stats import kruskal

from .models import Order

STAGES = ("warehouse", "linehaul", "last_mile")
DEFAULT_MIN_N = 200


def quantile(values: Sequence[float], q: float) -> Optional[float]:
    """q-th quantile (0 <= q <= 1) with linear interpolation; None if empty.

    Same definition as numpy's default. Sorts a copy: O(m log m).
    """
    if not values:
        return None
    if not 0 <= q <= 1:
        raise ValueError("q must be between 0 and 1")
    s = sorted(values)
    pos = (len(s) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (pos - lo)


def staged_orders(orders: Iterable[Order]) -> List[Order]:
    """Orders whose three stages can be measured (stage_hours is not None)."""
    return [o for o in orders if o.stage_hours() is not None]


def network_stage_p50(orders: Iterable[Order]) -> Dict[str, float]:
    """Network-wide median hours of each stage: the benchmark."""
    staged = [o.stage_hours() for o in staged_orders(orders)]
    return {s: quantile([h[s] for h in staged], 0.5) for s in STAGES}


REGIONS = ("same", "cross")


def is_cross_region(order: Order) -> bool:
    """True if the order ships from a warehouse outside the buyer's region."""
    return order.dc_ori != order.dc_des


def filter_region(orders: Iterable[Order], region: Optional[str]) -> List[Order]:
    """Keep same-region orders, cross-region orders, or all (region=None)."""
    if region is None:
        return list(orders)
    if region not in REGIONS:
        raise ValueError(f"region must be one of {REGIONS} or None")
    want_cross = region == "cross"
    return [o for o in orders if is_cross_region(o) == want_cross]


def warehouse_stage_table(orders: Iterable[Order], min_n: int = DEFAULT_MIN_N,
                          region: Optional[str] = None) -> List[dict]:
    """One row per warehouse: n, P50 and P90 of each stage, and P50 / benchmark P50.

    ``region`` = "same" or "cross" ranks warehouses only on that kind of
    shipping, with the benchmark computed over the same kind. This is the fair
    comparison: a warehouse that only ships across regions is not "slow" for
    taking longer than local deliveries.

    Sorted slowest first by total P50. Rows with n < min_n are kept and
    flagged low_sample.
    """
    staged = staged_orders(filter_region(orders, region))
    bench = network_stage_p50(staged)
    by_dc: Dict[int, List[dict]] = defaultdict(list)
    for o in staged:
        by_dc[o.dc_ori].append(o.stage_hours())

    rows = []
    for dc, hours in by_dc.items():
        row = {"dc": dc, "n": len(hours), "low_sample": len(hours) < min_n}
        for s in STAGES:
            values = [h[s] for h in hours]
            p50 = quantile(values, 0.5)
            row[f"{s}_p50"] = p50
            row[f"{s}_p90"] = quantile(values, 0.9)
            row[f"{s}_vs_network"] = p50 / bench[s] if bench[s] else None
        totals = [sum(h.values()) for h in hours]
        row["total_p50"] = quantile(totals, 0.5)
        row["total_p90"] = quantile(totals, 0.9)
        rows.append(row)
    return sorted(rows, key=lambda r: r["total_p50"], reverse=True)


def attribute_overdue(orders: Iterable[Order]) -> dict:
    """Which stage shows the largest excess duration among late orders?

    For each overdue order with measurable stages, the excess of a stage is its
    hours minus the network P50 of that stage; the stage with the largest
    excess is counted for that order. Returns the counts per stage and the
    number of orders counted; the counts sum to ``attributed``.

    This is a heuristic attribution, not a causal one: a warehouse stage 10 h
    above normal does not prove the order would have been on time had the
    warehouse been normal, because the promise, the distance and the other
    stages also decide whether the deadline is met.
    """
    orders = list(orders)
    bench = network_stage_p50(orders)
    counts = {s: 0 for s in STAGES}
    for o in orders:
        if not o.is_overdue:
            continue
        h = o.stage_hours()
        if h is None:
            continue
        largest = max(STAGES, key=lambda s: h[s] - bench[s])
        counts[largest] += 1
    return {"largest_excess_counts": counts, "attributed": sum(counts.values())}


# ---- order value vs. delivery time ------------------------------------------

def value_bins(orders: Iterable[Order], k: int = 5) -> List[List[Order]]:
    """Split orders into k bins of (almost) equal size by order amount.

    Orders are sorted by (amount, order_id) and cut into k consecutive chunks,
    so bin sizes differ by at most 1 and every order is in exactly one bin.
    Orders with the same amount may land in neighbouring bins at a boundary.
    """
    if k < 1:
        raise ValueError("k must be at least 1")
    ranked = sorted(orders, key=lambda o: (o.amount, o.order_id))
    n = len(ranked)
    return [ranked[i * n // k:(i + 1) * n // k] for i in range(k)]


def epsilon_squared(h: float, n: int) -> Optional[float]:
    """Effect size for Kruskal-Wallis H (epsilon squared).

    It measures how much of the variation in the RANKS of delivery times lies
    between the groups. It is not the share of variance in delivery hours
    explained by order value, and it says nothing about cause.
    """
    return h / (n - 1) if n > 1 else None


def value_vs_delivery(orders: Iterable[Order], k: int = 5) -> dict:
    """Delivery time and overdue rate by order-value bin, split by
    same-region vs. cross-region shipping (dc_ori == dc_des or not).

    Uses orders whose overdue status is defined. Bins are cut once over all
    those orders, so the same amount ranges apply to both strata.
    """
    judged = [o for o in orders if o.is_overdue is not None]
    bins = value_bins(judged, k)
    result = {"bins": [], "tests": {}}
    for i, group in enumerate(bins):
        amounts = [o.amount for o in group]
        entry = {"bin": i + 1, "n": len(group),
                 "amount_min": min(amounts) if amounts else None,
                 "amount_max": max(amounts) if amounts else None,
                 "overdue_rate": (sum(o.is_overdue for o in group) / len(group)) if group else None}
        for label, same in (("same_region", True), ("cross_region", False)):
            sub = [o for o in group if is_cross_region(o) != same]
            hours = [o.total_hours for o in sub]
            entry[label] = {
                "n": len(sub),
                "p50_hours": quantile(hours, 0.5),
                "p90_hours": quantile(hours, 0.9),
                "overdue_rate": (sum(o.is_overdue for o in sub) / len(sub)) if sub else None,
            }
        result["bins"].append(entry)

    for label, same in (("same_region", True), ("cross_region", False)):
        groups = [[o.total_hours for o in g if is_cross_region(o) != same] for g in bins]
        groups = [g for g in groups if g]
        n = sum(len(g) for g in groups)
        distinct = {v for g in groups for v in g}
        if len(groups) >= 2 and len(distinct) >= 2:  # H is undefined if all values tie
            h, p = kruskal(*groups)
            result["tests"][label] = {"H": h, "p": p, "epsilon_squared": epsilon_squared(h, n), "n": n}
    return result
