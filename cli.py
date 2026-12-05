"""Command-line interface for JD Fulfillment Explorer.

Examples:
    python cli.py summary
    python cli.py overdue --start 2018-03-08 --end 2018-03-09
    python cli.py overdue --start 2018-03-08 --end 2018-03-09 --dc 4
    python cli.py order d0cf5cc6db
"""

from __future__ import annotations

import argparse
import time
from datetime import datetime

from jdfx.index import OrderStore
from jdfx.loader import load_orders


def parse_day(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d")


def cmd_summary(store: OrderStore) -> None:
    orders = list(store.by_id.values())
    delivered = [o for o in orders if o.is_delivered]
    judged = [o for o in delivered if o.is_overdue is not None]
    overdue = [o for o in judged if o.is_overdue]
    print(f"orders loaded:            {len(orders):,}")
    print(f"  JD self-operated:       {sum(o.order_type == 1 for o in orders):,}")
    print(f"  third-party:            {sum(o.order_type == 2 for o in orders):,}")
    print(f"orders with delivery:     {len(delivered):,}")
    print(f"  with a promise:         {len(judged):,}")
    print(f"  overdue:                {len(overdue):,} ({len(overdue) / len(judged):.1%})")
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


if __name__ == "__main__":
    main()
