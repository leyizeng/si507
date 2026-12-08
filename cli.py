"""Command-line interface for JD Fulfillment Explorer.

Examples:
    python cli.py summary
    python cli.py overdue --start 2018-03-08 --end 2018-03-09
    python cli.py overdue --start 2018-03-08 --end 2018-03-09 --dc 4
    python cli.py order fea09b4ee6
    python cli.py stages
    python cli.py value
"""

from __future__ import annotations

import argparse
import time
from datetime import datetime

from jdfx import analysis
from jdfx.index import OrderStore
from jdfx.loader import load_orders
from jdfx.stats import summarize


def parse_day(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d")


def cmd_summary(store: OrderStore) -> None:
    s = summarize(store.by_id.values())
    pct = "n/a" if s["overdue_rate"] is None else f"{s['overdue_rate']:.1%}"
    print(f"orders loaded:            {s['orders']:,}")
    print(f"  JD self-operated:       {s['self_operated']:,}")
    print(f"  third-party:            {s['third_party']:,}")
    print(f"orders with delivery:     {s['delivered']:,}")
    print(f"  invalid (excluded):     {s['invalid_delivery']:,}")
    print(f"  judged (has promise):   {s['judged']:,}")
    print(f"  overdue:                {s['overdue']:,} ({pct})")
    print(f"warehouses:               {len(store.by_warehouse)}")


def cmd_overdue(store: OrderStore, args) -> None:
    start, end = parse_day(args.start), parse_day(args.end)
    found = store.overdue(start, end, args.dc)
    where = f" from warehouse {args.dc}" if args.dc is not None else ""
    print(f"{len(found):,} overdue orders placed in [{args.start}, {args.end}){where}")
    for o in found[: args.limit]:
        print(f"  {o.order_id}  ordered {o.order_time}  promise {o.promise_days}d  "
              f"took {o.delivery_days}d  dc {o.dc_ori}->{o.dc_des}")


def cmd_order(store: OrderStore, args) -> None:
    o = store.get(args.order_id)
    if o is None:
        print("order not found")
        return
    print(f"order {o.order_id}  user {o.user_id}  type {o.order_type}  ordered {o.order_time}")
    print(f"  amount {o.amount:.2f}  lines {len(o.lines)}  packages {len(o.packages)}")
    print(f"  promise {o.promise_days}  delivered {o.delivered_time}  overdue {o.is_overdue}")
    print(f"  stages (hours) {o.stage_hours()}")


def cmd_stages(store: OrderStore, args) -> None:
    orders = analysis.filter_region(store.by_id.values(), args.region)
    scope = {"same": "same-region orders", "cross": "cross-region orders", None: "all orders"}[args.region]
    print(f"scope: {scope} ({len(orders):,})")
    bench = analysis.network_stage_p50(orders)
    print("benchmark P50 (hours): " + ", ".join(f"{s} {bench[s]:.1f}" for s in analysis.STAGES))
    print(f"\n{'dc':>4} {'n':>6}  {'total P50':>9} {'P90':>6}   x benchmark P50:"
          f"{'warehouse':>9} {'linehaul':>8} {'last_mile':>9}")
    for r in analysis.warehouse_stage_table(orders, args.min_n)[: args.limit]:
        flag = "  (low sample)" if r["low_sample"] else ""
        print(f"{r['dc']:>4} {r['n']:>6}  {r['total_p50']:>9.1f} {r['total_p90']:>6.1f}   "
              f"{'':>14}{r['warehouse_vs_network']:>9.2f} {r['linehaul_vs_network']:>8.2f} "
              f"{r['last_mile_vs_network']:>9.2f}{flag}")
    att = analysis.attribute_overdue(orders)
    print(f"\nlate orders by stage with the largest excess over benchmark "
          f"(heuristic, not proof of cause): {att['attributed']:,}")
    for s, n in att["largest_excess_counts"].items():
        print(f"  largest excess in {s:<10} {n:>7,}  ({n / att['attributed']:.1%})")


def cmd_value(store: OrderStore, args) -> None:
    result = analysis.value_vs_delivery(store.by_id.values(), args.bins)
    print(f"{'bin':>3} {'amount range':>18}   {'same region: n, P50 h, overdue':>32}   "
          f"{'cross region: n, P50 h, overdue':>33}")
    for e in result["bins"]:
        cells = []
        for key in ("same_region", "cross_region"):
            c = e[key]
            cells.append(f"{c['n']:>7,} {c['p50_hours']:>7.1f} {c['overdue_rate']:>7.1%}")
        print(f"{e['bin']:>3} {e['amount_min']:>8.1f}-{e['amount_max']:<9.1f}   "
              f"{cells[0]:>32}   {cells[1]:>33}")
    print("\nKruskal-Wallis on delivery hours across bins:")
    for key, t in result["tests"].items():
        print(f"  {key:<13} H={t['H']:.0f}  p={t['p']:.1e}  rank effect size eps^2={t['epsilon_squared']:.3f}")


def main() -> None:
    parser = argparse.ArgumentParser(description="JD Fulfillment Explorer")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("summary", help="load the data and print basic counts")
    p = sub.add_parser("overdue", help="overdue orders placed in a date window")
    p.add_argument("--start", required=True, help="YYYY-MM-DD, inclusive")
    p.add_argument("--end", required=True, help="YYYY-MM-DD, exclusive")
    p.add_argument("--dc", type=int, default=None, help="only this warehouse")
    p.add_argument("--limit", type=int, default=10)
    p = sub.add_parser("order", help="details of one order")
    p.add_argument("order_id")
    p = sub.add_parser("stages", help="stage times by warehouse + overdue attribution")
    p.add_argument("--min-n", type=int, default=analysis.DEFAULT_MIN_N)
    p.add_argument("--region", choices=analysis.REGIONS, default=None,
                   help="rank only same-region or only cross-region shipping")
    p.add_argument("--limit", type=int, default=56)
    p = sub.add_parser("value", help="order value vs. delivery time")
    p.add_argument("--bins", type=int, default=5)
    args = parser.parse_args()

    t0 = time.perf_counter()
    store = OrderStore(load_orders())
    print(f"(loaded and indexed in {time.perf_counter() - t0:.1f}s)\n")

    if args.command == "summary":
        cmd_summary(store)
    elif args.command == "overdue":
        cmd_overdue(store, args)
    elif args.command == "order":
        cmd_order(store, args)
    elif args.command == "stages":
        cmd_stages(store, args)
    elif args.command == "value":
        cmd_value(store, args)


if __name__ == "__main__":
    main()
