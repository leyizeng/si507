"""Tests for jdfx.dashboard, the data behind the Streamlit app."""

from datetime import date, datetime, timedelta

from jdfx.dashboard import (
    daily_overdue, day_window, filter_orders, headline, order_detail,
    overdue_table, peak_days, time_query,
)
from jdfx.index import OrderStore
from jdfx.models import Order, OrderLine, Package


def order(oid, ordered, hours_to_deliver=None, promise=1, dc=1, dest=None):
    o = Order(oid, "u", ordered, 1, promise, dc, dc if dest is None else dest,
              lines=[OrderLine("s", 1, 10.0, 10.0, 0.0, False)])
    if hours_to_deliver is not None:
        ship = ordered.replace(minute=0, second=0) + timedelta(hours=1)
        arr = ordered.replace(minute=0, second=0) + timedelta(hours=hours_to_deliver)
        o.packages.append(Package(oid + "p", oid, ship, ship, arr))
    return o


def test_day_window_covers_whole_days_inclusive():
    start, end = day_window(date(2018, 3, 8), date(2018, 3, 9))
    assert start == datetime(2018, 3, 8) and end == datetime(2018, 3, 10)


def test_filter_orders_includes_both_end_days_and_nothing_else():
    orders = [order(f"o{d}", datetime(2018, 3, d, 23, 59)) for d in range(1, 11)]
    got = filter_orders(OrderStore(orders), date(2018, 3, 3), date(2018, 3, 5))
    assert sorted(o.order_id for o in got) == ["o3", "o4", "o5"]


def test_filter_orders_by_warehouse_and_region():
    t = datetime(2018, 3, 8, 9)
    orders = [order("a", t, dc=1), order("b", t, dc=2), order("c", t, dc=2, dest=5)]
    store = OrderStore(orders)
    day = date(2018, 3, 8)
    assert [o.order_id for o in filter_orders(store, day, day, dc=2)] in (["b", "c"], ["c", "b"])
    assert [o.order_id for o in filter_orders(store, day, day, dc=2, region="cross")] == ["c"]


def test_peak_days_uses_threshold():
    orders = [order(f"a{i}", datetime(2018, 3, 1, 9)) for i in range(5)]
    orders += [order(f"b{i}", datetime(2018, 3, 2, 9)) for i in range(2)]
    assert peak_days(orders, threshold=5) == [date(2018, 3, 1)]


def test_daily_overdue_counts_only_judged_orders():
    d = datetime(2018, 3, 8, 9)  # before 11:00 -> due by end of day
    orders = [order("late", d, 20), order("ok", d, 5), order("open", d), order("np", d, 5, promise=None)]
    assert daily_overdue(orders) == [{"date": date(2018, 3, 8), "judged": 2, "overdue": 1, "rate": 0.5}]


def test_overdue_table_lists_only_late_orders_worst_first():
    d = datetime(2018, 3, 8, 9)
    orders = [order("a", d, 20), order("b", d, 40), order("ok", d, 5)]
    rows = overdue_table(orders)
    assert [r["order_id"] for r in rows] == ["b", "a"]
    assert rows[0]["hours_late"] == 40 - 15  # deadline is midnight, 15 h after 09:00


def test_order_detail_reports_deadline_and_status():
    o = order("x", datetime(2018, 3, 8, 12, 30), 30)  # due 15:00 next day; arrives 18:00
    info = order_detail(o)
    assert info["deadline"] == datetime(2018, 3, 9, 15)
    assert info["overdue"] is True and len(info["packages"]) == 1


def test_time_query_agrees_with_linear_scan():
    orders = [order(f"o{i}", datetime(2018, 3, 1) + timedelta(hours=i)) for i in range(24 * 20)]
    result = time_query(OrderStore(orders), date(2018, 3, 5), date(2018, 3, 6), repeats=2)
    assert result["k"] == 48 and result["n"] == 480 and result["same_result"]


def test_headline_numbers_are_consistent():
    d = datetime(2018, 3, 8, 9)
    orders = [order(f"l{i}", d, 40) for i in range(3)] + [order(f"k{i}", d, 5) for i in range(7)]
    h = headline(OrderStore(orders))
    assert h["judged"] == 10 and h["overdue"] == 3 and h["overdue_rate"] == 0.3
    assert abs(sum(h["largest_excess_share"].values()) - 1) < 1e-9
    assert len(h["value_bins"]) == 5
    assert all(b["amount_min"] <= b["amount_max"] for b in h["value_bins"])
