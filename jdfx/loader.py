"""Read the JD CSV files and build Order objects.

Cleaning applied (see the data contract in SPEC.md):
    - order_time comes in two formats ("2018-03-01 17:14:25.0" and
      "2018-03-01 17:14:25"); both are parsed.
    - promise "-" becomes None.
    - packages are attached to their order by order_ID; packages whose order is
      missing from the orders file are dropped (none in the current data).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Dict, List

import pandas as pd

from .models import Order, OrderLine, Package

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
ORDER_FILE = "JD_order_data.csv"
DELIVERY_FILE = "JD_delivery_data.csv"

DISCOUNT_COLUMNS = [
    "direct_discount_per_unit",
    "quantity_discount_per_unit",
    "bundle_discount_per_unit",
    "coupon_discount_per_unit",
]


def parse_time(value: str) -> datetime:
    """Parse a source timestamp, with or without a trailing fraction like '.0'."""
    value = value.strip()
    if "." in value:
        value = value.split(".", 1)[0]
    return datetime.strptime(value, "%Y-%m-%d %H:%M:%S")


def parse_promise(value: str):
    value = str(value).strip()
    return None if value in ("-", "", "nan") else int(value)


def build_orders(order_df: pd.DataFrame, delivery_df: pd.DataFrame) -> List[Order]:
    """Turn the two raw tables into Order objects (one per distinct order_ID)."""
    orders: Dict[str, Order] = {}
    discounts = order_df[DISCOUNT_COLUMNS].astype(float).sum(axis=1).tolist()

    for row, discount in zip(order_df.itertuples(index=False), discounts):
        order = orders.get(row.order_ID)
        if order is None:
            order = Order(
                order_id=row.order_ID,
                user_id=row.user_ID,
                order_time=parse_time(row.order_time),
                order_type=int(row.type),
                promise_days=parse_promise(row.promise),
                dc_ori=int(row.dc_ori),
                dc_des=int(row.dc_des),
            )
            orders[row.order_ID] = order
        order.lines.append(
            OrderLine(
                sku_id=row.sku_ID,
                quantity=int(row.quantity),
                original_unit_price=float(row.original_unit_price),
                final_unit_price=float(row.final_unit_price),
                total_discount_per_unit=float(discount),
                is_gift=int(row.gift_item) == 1,  # the CSV value is the string "0" or "1"
            )
        )

    packages: Dict[str, List[Package]] = defaultdict(list)
    for row in delivery_df.itertuples(index=False):
        packages[row.order_ID].append(
            Package(
                package_id=row.package_ID,
                order_id=row.order_ID,
                ship_out_time=parse_time(row.ship_out_time),
                arr_station_time=parse_time(row.arr_station_time),
                arr_time=parse_time(row.arr_time),
            )
        )
    for order_id, pkgs in packages.items():
        if order_id in orders:
            orders[order_id].packages.extend(pkgs)

    return list(orders.values())


def load_orders(data_dir: Path = DATA_DIR, nrows: int | None = None) -> List[Order]:
    """Load orders and deliveries from ``data_dir`` (run get_data.py first)."""
    order_df = pd.read_csv(data_dir / ORDER_FILE, dtype=str, nrows=nrows)
    delivery_df = pd.read_csv(data_dir / DELIVERY_FILE, dtype=str)
    return build_orders(order_df, delivery_df)
