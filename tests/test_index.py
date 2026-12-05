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

T0 = datetime(2018, 3, 1)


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
        assert index.range(a, b) == linear_range(orders, a, b)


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
    assert store.overdue(a, b, dc=2) == expected


# ---- definitions in the Order class --------------------------------------

def test_overdue_uses_calendar_days_against_promise():
    t = datetime(2018, 3, 8, 22, 0)
    on_time = make_order("a", t, promise=1, arrive=datetime(2018, 3, 9, 23, 0))
    late = make_order("b", t, promise=1, arrive=datetime(2018, 3, 10, 1, 0))
    no_promise = make_order("c", t, promise=None, arrive=datetime(2018, 3, 20))
    not_delivered = make_order("d", t, promise=1)
    assert on_time.is_overdue is False
    assert late.is_overdue is True
    assert no_promise.is_overdue is None
    assert not_delivered.is_overdue is None


def test_multi_package_order_counts_once_and_uses_last_package():
    """A 3-package order is one overdue order, judged by its last package."""
    t = datetime(2018, 3, 8, 10, 0)
    pkgs = [Package(f"p{i}", "multi", t, t, t + timedelta(days=d)) for i, d in enumerate([0, 1, 3])]
    order = make_order("multi", t, promise=2, packages=pkgs)
    store = OrderStore([order])
    assert order.delivered_time == t + timedelta(days=3)
    assert len(store.overdue(T0, T0 + timedelta(days=31))) == 1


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
    assert store.by_time.range(a, b) == linear_range(orders, a, b)
