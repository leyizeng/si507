"""Tests for the core contract: indexed queries agree with a brute-force scan,
and per-warehouse counts add up to the total.

Most tests use small hand-made orders so they run without the real data.
The last test runs on the real data only if data/ has been downloaded.
"""

import random
from datetime import datetime, timedelta

import pytest

from jdfx.index import OrderStore, TimeIndex, linear_range
from jdfx.loader import DATA_DIR, ORDER_FILE, load_orders, parse_time
from jdfx.models import Order, OrderLine, Package
from jdfx.stats import summarize

T0 = datetime(2018, 3, 1)


def ids(orders):
    """Order IDs as a set, to compare results regardless of order."""
    return {o.order_id for o in orders}


def make_order(order_id, order_time, dc=1, promise=1, arrive=None, packages=None):
    """Build a one-line order; ``arrive`` adds a single package arriving then."""
    order = Order(
        order_id=order_id, user_id="u", order_time=order_time, order_type=1,
        promise_days=promise, dc_ori=dc, dc_des=dc,
        lines=[OrderLine("sku", 1, 10.0, 8.0, 2.0, False)],
    )
    if arrive is not None:
        order.packages.append(
            Package(order_id + "-p", order_id, order_time, order_time, arrive)
        )
    for p in packages or []:
        order.packages.append(p)
    return order


def random_orders(n, seed=0):
    rng = random.Random(seed)
    orders = []
    for i in range(n):
        t = T0 + timedelta(hours=rng.randint(0, 31 * 24 - 1), minutes=rng.randint(0, 59))
        orders.append(make_order(
            f"o{i}", t, dc=rng.randint(1, 5), promise=rng.choice([None, 1, 2, 3]),
            arrive=t + timedelta(hours=rng.randint(1, 120)) if rng.random() < 0.8 else None,
        ))
    return orders


# ---- contract 1: index == brute force ------------------------------------

def test_range_matches_linear_scan_on_random_windows():
    orders = random_orders(2000)
    index = TimeIndex(orders)
    rng = random.Random(1)
    for _ in range(200):
        a = T0 + timedelta(hours=rng.randint(-24, 32 * 24))
        b = a + timedelta(hours=rng.randint(0, 10 * 24))
        got = index.range(a, b)
        assert ids(got) == ids(linear_range(orders, a, b))
        assert len(got) == len(ids(got))  # no order returned twice
        assert all(x.order_time <= y.order_time for x, y in zip(got, got[1:]))


def test_window_is_half_open_at_both_edges():
    """An order exactly at `end` belongs to the next window, not this one."""
    at_start = make_order("start", datetime(2018, 3, 8))
    last_second = make_order("last", datetime(2018, 3, 8, 23, 59, 59))
    at_end = make_order("end", datetime(2018, 3, 9))
    index = TimeIndex([at_end, last_second, at_start])
    got = index.range(datetime(2018, 3, 8), datetime(2018, 3, 9))
    assert [o.order_id for o in got] == ["start", "last"]


def test_adjacent_windows_cover_every_order_exactly_once():
    orders = random_orders(1000, seed=2)
    index = TimeIndex(orders)
    days = [T0 + timedelta(days=d) for d in range(32)]
    seen = [o.order_id for a, b in zip(days, days[1:]) for o in index.range(a, b)]
    assert sorted(seen) == sorted(o.order_id for o in orders)


def test_empty_and_reversed_windows_return_nothing():
    index = TimeIndex(random_orders(50))
    assert index.range(T0, T0) == []
    assert index.range(T0 + timedelta(days=2), T0) == []


# ---- contract 2: per-warehouse counts add up -------------------------------

def test_overdue_by_warehouse_sums_to_total():
    store = OrderStore(random_orders(3000, seed=3))
    rng = random.Random(4)
    for _ in range(50):
        a = T0 + timedelta(hours=rng.randint(0, 30 * 24))
        b = a + timedelta(hours=rng.randint(1, 7 * 24))
        assert sum(store.overdue_by_warehouse(a, b).values()) == len(store.overdue(a, b))


def test_warehouse_filter_matches_brute_force():
    orders = random_orders(1500, seed=5)
    store = OrderStore(orders)
    a, b = T0 + timedelta(days=3), T0 + timedelta(days=10)
    expected = [o for o in linear_range(orders, a, b) if o.dc_ori == 2 and o.is_overdue]
    assert ids(store.overdue(a, b, dc=2)) == ids(expected)


# ---- definitions in the Order class --------------------------------------

def test_promise_one_follows_jd_cutoff_rule():
    """JD's rule: before 11:00 -> same day; 11:00-22:59 -> before 15:00 next day;
    23:00 or later -> treated as the next morning's order (our assumption)."""
    def late(ordered, arrived):
        return make_order("x", ordered, promise=1, arrive=arrived).is_overdue
    d = datetime(2018, 3, 8)
    # ordered before 11:00: must arrive the same day
    assert late(d.replace(hour=10, minute=59), datetime(2018, 3, 8, 23)) is False
    assert late(d.replace(hour=10, minute=59), datetime(2018, 3, 9, 0)) is True
    # ordered 11:00-22:59: must arrive before 15:00 the next day
    assert late(d.replace(hour=11), datetime(2018, 3, 9, 14)) is False
    assert late(d.replace(hour=11), datetime(2018, 3, 9, 15)) is True
    assert late(d.replace(hour=22, minute=59), datetime(2018, 3, 9, 15)) is True
    # ordered 23:00 or later: by the end of the next day
    assert late(d.replace(hour=23), datetime(2018, 3, 9, 23)) is False
    assert late(d.replace(hour=23, minute=30), datetime(2018, 3, 10, 0)) is True


def test_promise_of_several_days_allows_until_end_of_day_t_plus_x():
    t = datetime(2018, 3, 8, 22, 0)
    assert make_order("a", t, promise=3, arrive=datetime(2018, 3, 11, 23)).is_overdue is False
    assert make_order("b", t, promise=3, arrive=datetime(2018, 3, 12, 0)).is_overdue is True


def test_overdue_is_undefined_without_promise_or_delivery():
    t = datetime(2018, 3, 8, 22, 0)
    assert make_order("c", t, promise=None, arrive=datetime(2018, 3, 20)).is_overdue is None
    assert make_order("d", t, promise=1).is_overdue is None


def test_multi_package_order_counts_once_and_uses_last_package():
    """A 3-package order is one overdue order, judged by its last package."""
    t = datetime(2018, 3, 8, 10, 0)
    pkgs = [Package(f"p{i}", "multi", t, t, t + timedelta(days=d)) for i, d in enumerate([0, 1, 3])]
    order = make_order("multi", t, promise=2, packages=pkgs)
    store = OrderStore([order])
    assert order.delivered_time == t + timedelta(days=3)
    assert len(store.overdue(T0, T0 + timedelta(days=31))) == 1


def test_delivered_before_ordered_is_excluded_not_counted_on_time():
    """Seen in the source (5 orders). Must not count as an on-time delivery."""
    t = datetime(2018, 3, 8, 15, 0)
    bad = make_order("bad", t, promise=1, arrive=datetime(2018, 3, 8, 9, 0))
    assert bad.is_delivered and not bad.has_valid_delivery
    assert bad.is_overdue is None
    assert bad.delivery_days is None and bad.total_hours is None


def test_shipped_within_the_order_hour_keeps_stage_analysis():
    """Order 10:35, ship-out stored as 10:00 (hour precision): warehouse stage = 0."""
    t = datetime(2018, 3, 8, 10, 35)
    pkg = Package("p", "fast", datetime(2018, 3, 8, 10), datetime(2018, 3, 8, 14),
                  datetime(2018, 3, 8, 18))
    stages = make_order("fast", t, packages=[pkg]).stage_hours()
    assert stages == {"warehouse": 0.0, "linehaul": 4.0, "last_mile": 4.0}


def test_stage_analysis_rejects_ship_out_in_an_earlier_hour():
    t = datetime(2018, 3, 8, 10, 35)
    pkg = Package("p", "early", datetime(2018, 3, 8, 9), datetime(2018, 3, 8, 14),
                  datetime(2018, 3, 8, 18))
    assert make_order("early", t, packages=[pkg]).stage_hours() is None


def test_stage_analysis_rejects_out_of_order_package_but_overdue_still_judged():
    """Arrives before reaching the station (507 source packages)."""
    t = datetime(2018, 3, 8, 10, 0)
    pkg = Package("p", "odd", datetime(2018, 3, 8, 12), datetime(2018, 3, 9, 20),
                  datetime(2018, 3, 9, 8))
    order = make_order("odd", t, promise=2, packages=[pkg])
    assert order.stage_hours() is None
    assert order.is_overdue is False


def test_summary_of_empty_input_has_no_rate_and_does_not_crash():
    s = summarize([])
    assert s["orders"] == 0 and s["judged"] == 0 and s["overdue_rate"] is None


def test_summary_rate_ignores_orders_that_cannot_be_judged():
    t = datetime(2018, 3, 8, 10, 0)
    orders = [
        make_order("late", t, promise=1, arrive=datetime(2018, 3, 11)),
        make_order("ok", t, promise=1, arrive=datetime(2018, 3, 8, 20)),
        make_order("no_promise", t, promise=None, arrive=datetime(2018, 3, 20)),
        make_order("bad", t, promise=1, arrive=datetime(2018, 3, 7)),
        make_order("not_delivered", t, promise=1),
    ]
    s = summarize(orders)
    assert (s["delivered"], s["invalid_delivery"], s["judged"], s["overdue"]) == (4, 1, 2, 1)
    assert s["overdue_rate"] == 0.5


def test_gift_lines_with_negative_price_add_nothing_to_order_amount():
    """Seen in the source: a free gift carrying a -0.5 'final price'."""
    paid = OrderLine("a", 2, 50.0, 40.0, 10.0, False)
    gift = OrderLine("g", 2, 0.0, -0.5, 0.5, True)
    order = make_order("x", T0)
    order.lines = [paid, gift]
    assert gift.price_is_consistent()
    assert order.amount == 80.0


def test_price_check_rejects_a_line_whose_discounts_do_not_add_up():
    assert not OrderLine("a", 1, 100.0, 90.0, 5.0, False).price_is_consistent()


def test_parse_time_accepts_both_source_formats():
    assert parse_time("2018-03-01 17:14:25.0") == datetime(2018, 3, 1, 17, 14, 25)
    assert parse_time("2018-03-03 16:12:42") == datetime(2018, 3, 3, 16, 12, 42)


# ---- real data (skipped if not downloaded) -----------------------------------

@pytest.mark.skipif(not (DATA_DIR / ORDER_FILE).exists(), reason="run get_data.py first")
def test_real_data_loads_every_order_and_keeps_price_invariant():
    orders = load_orders()
    assert len(orders) == 486_928  # distinct order_IDs in JD_order_data.csv
    assert all(line.price_is_consistent() for o in orders for line in o.lines)
    store = OrderStore(orders)
    a, b = datetime(2018, 3, 8), datetime(2018, 3, 9)
    assert ids(store.by_time.range(a, b)) == ids(linear_range(orders, a, b))


# ---- complexity, independent of machine speed -------------------------------

class CountingTime:
    """Wraps a datetime and counts the comparisons binary search makes."""
    count = 0

    def __init__(self, value):
        self.value = value

    def __lt__(self, other):
        CountingTime.count += 1
        return self.value < other.value

    def __le__(self, other):
        return self.value <= other.value


@pytest.mark.parametrize("n", [1_000, 10_000, 100_000])
def test_range_query_makes_logarithmic_comparisons(n):
    """A window query costs two binary searches: at most about 2 * log2(n)
    comparisons, whatever the window. A linear search would need up to n."""
    import math
    orders = [make_order(f"o{i}", T0 + timedelta(seconds=30 * i)) for i in range(n)]
    index = TimeIndex(orders)
    index._times = [CountingTime(t) for t in index._times]
    CountingTime.count = 0
    start, end = T0 + timedelta(seconds=30 * (n // 3)), T0 + timedelta(seconds=30 * (n // 2))
    found = index.range(CountingTime(start), CountingTime(end))
    assert len(found) == n // 2 - n // 3
    assert CountingTime.count <= 2 * (math.ceil(math.log2(n + 1)) + 1)
