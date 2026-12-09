"""Tests for jdfx.analysis: quantiles, warehouse stage table, overdue
attribution, and value bins."""

import random
from datetime import datetime, timedelta

import numpy as np
import pytest

from jdfx.analysis import (
    STAGES, attribute_overdue, network_stage_p50, quantile, value_bins,
    value_vs_delivery, warehouse_stage_table,
)
from jdfx.models import Order, OrderLine, Package

T0 = datetime(2018, 3, 1)


def staged_order(oid, dc, wh, line, last, promise=2, price=10.0, dest=None):
    """An order placed on the hour whose stages take exactly wh, line, last hours."""
    t = T0 + timedelta(hours=random.Random(oid).randint(0, 600))
    ship = t + timedelta(hours=wh)
    station = ship + timedelta(hours=line)
    pkg = Package(oid + "-p", oid, ship, station, station + timedelta(hours=last))
    return Order(oid, "u", t, 1, promise, dc, dc if dest is None else dest,
                 lines=[OrderLine("s", 1, price, price, 0.0, False)], packages=[pkg])


# ---- quantile ---------------------------------------------------------------

def test_quantile_matches_numpy_on_random_data():
    rng = random.Random(0)
    for _ in range(50):
        values = [rng.uniform(0, 500) for _ in range(rng.randint(1, 300))]
        for q in (0, 0.1, 0.5, 0.9, 1):
            assert quantile(values, q) == pytest.approx(np.quantile(values, q))


def test_quantile_edge_cases():
    assert quantile([], 0.5) is None
    assert quantile([7.0], 0.9) == 7.0
    with pytest.raises(ValueError):
        quantile([1.0], 1.5)


def test_median_is_robust_to_one_extreme_order():
    """Why P50, not the mean: one 600-hour order barely moves it."""
    normal = [20.0] * 99
    assert quantile(normal + [600.0], 0.5) == 20.0


# ---- warehouse stage table ---------------------------------------------------

def test_table_finds_the_slow_warehouse_and_the_slow_stage():
    orders = [staged_order(f"a{i}", 1, 2, 16, 4) for i in range(300)]
    orders += [staged_order(f"b{i}", 2, 10, 16, 4) for i in range(300)]  # slow warehouse stage
    rows = warehouse_stage_table(orders, min_n=200)
    assert rows[0]["dc"] == 2  # slowest first
    assert rows[0]["warehouse_p50"] == 10 and rows[0]["linehaul_p50"] == 16
    assert rows[0]["warehouse_vs_network"] > 1 > rows[1]["warehouse_vs_network"]


def test_small_warehouses_are_ranked_but_flagged():
    orders = [staged_order(f"a{i}", 1, 2, 16, 4) for i in range(250)]
    orders += [staged_order(f"b{i}", 2, 2, 16, 4) for i in range(30)]
    rows = {r["dc"]: r for r in warehouse_stage_table(orders, min_n=200)}
    assert set(rows) == {1, 2}
    assert rows[2]["low_sample"] and not rows[1]["low_sample"]


def test_p90_is_never_below_p50():
    rng = random.Random(1)
    orders = [staged_order(f"o{i}", rng.randint(1, 4), rng.randint(0, 9),
                           rng.randint(1, 40), rng.randint(0, 9)) for i in range(800)]
    for row in warehouse_stage_table(orders):
        for s in STAGES + ("total",):
            assert row[f"{s}_p90"] >= row[f"{s}_p50"]


# ---- overdue attribution -------------------------------------------------------

def test_attribution_blames_the_stage_with_the_largest_excess():
    normal = [staged_order(f"n{i}", 1, 2, 16, 4, promise=3) for i in range(100)]
    late_wh = [staged_order(f"w{i}", 1, 60, 16, 4, promise=1) for i in range(7)]
    late_lm = [staged_order(f"l{i}", 1, 2, 16, 50, promise=1) for i in range(3)]
    result = attribute_overdue(normal + late_wh + late_lm)
    assert result["largest_excess_counts"] == {"warehouse": 7, "linehaul": 0, "last_mile": 3}
    assert result["attributed"] == 10


def test_attribution_counts_add_up_and_ignore_on_time_orders():
    rng = random.Random(2)
    orders = [staged_order(f"o{i}", 1, rng.randint(0, 30), rng.randint(1, 60),
                           rng.randint(0, 30), promise=rng.choice([1, 2, 3])) for i in range(500)]
    result = attribute_overdue(orders)
    overdue_with_stages = sum(1 for o in orders if o.is_overdue and o.stage_hours())
    assert sum(result["largest_excess_counts"].values()) == result["attributed"] == overdue_with_stages


# ---- value bins --------------------------------------------------------------

def test_value_bins_partition_orders_into_equal_sizes():
    rng = random.Random(3)
    orders = [staged_order(f"o{i}", 1, 2, 16, 4, price=rng.choice([9.9, 49, 99, 199]))
              for i in range(1003)]
    bins = value_bins(orders, 5)
    sizes = [len(b) for b in bins]
    assert sum(sizes) == 1003 and max(sizes) - min(sizes) <= 1
    flat = [o.order_id for b in bins for o in b]
    assert len(set(flat)) == 1003  # every order exactly once
    for lower, upper in zip(bins, bins[1:]):
        assert max(o.amount for o in lower) <= min(o.amount for o in upper)


def test_value_vs_delivery_splits_same_and_cross_region():
    same = [staged_order(f"s{i}", 1, 2, 10, 4, price=10.0 + i) for i in range(50)]
    cross = [staged_order(f"c{i}", 1, 2, 40, 4, price=10.0 + i, dest=9) for i in range(50)]
    result = value_vs_delivery(same + cross, k=5)
    for entry in result["bins"]:
        assert entry["same_region"]["n"] + entry["cross_region"]["n"] == entry["n"]
        assert entry["cross_region"]["p50_hours"] > entry["same_region"]["p50_hours"]


# ---- same-region vs. cross-region ranking -----------------------------------------

def test_region_filter_partitions_orders():
    from jdfx.analysis import filter_region
    orders = [staged_order(f"s{i}", 1, 2, 10, 4) for i in range(30)]
    orders += [staged_order(f"c{i}", 1, 2, 40, 4, dest=9) for i in range(20)]
    same, cross = filter_region(orders, "same"), filter_region(orders, "cross")
    assert len(same) == 30 and len(cross) == 20
    assert {o.order_id for o in same} | {o.order_id for o in cross} == {o.order_id for o in orders}
    with pytest.raises(ValueError):
        filter_region(orders, "nearby")


def test_cross_region_warehouse_is_judged_against_cross_region_peers():
    """A national warehouse (all cross-region, 40 h linehaul) tops the overall
    ranking, but compared with other cross-region shipping it is normal."""
    local = [staged_order(f"l{i}", 1, 2, 10, 4) for i in range(300)]
    national = [staged_order(f"n{i}", 2, 2, 40, 4, dest=9) for i in range(300)]
    other_cross = [staged_order(f"o{i}", 3, 2, 40, 4, dest=8) for i in range(300)]
    everything = local + national + other_cross
    assert warehouse_stage_table(everything)[0]["dc"] in (2, 3)
    cross_rows = warehouse_stage_table(everything, region="cross")
    assert {r["dc"] for r in cross_rows} == {2, 3}
    assert all(r["linehaul_vs_network"] == 1.0 for r in cross_rows)
    assert [r["dc"] for r in warehouse_stage_table(everything, region="same")] == [1]


def test_value_bin_overall_rate_combines_both_regions():
    same = [staged_order(f"s{i}", 1, 2, 10, 4, price=10.0 + i, promise=2) for i in range(50)]
    cross_late = [staged_order(f"c{i}", 1, 2, 200, 4, price=10.0 + i, promise=2, dest=9)
                  for i in range(50)]
    for e in value_vs_delivery(same + cross_late, k=5)["bins"]:
        weighted = (e["same_region"]["overdue_rate"] * e["same_region"]["n"]
                    + e["cross_region"]["overdue_rate"] * e["cross_region"]["n"]) / e["n"]
        assert e["overdue_rate"] == pytest.approx(weighted)
