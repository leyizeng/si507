"""Domain classes: OrderLine, Package, Order.

An order is the unit the system reasons about. One order has one or more
order lines (one per SKU bought) and zero or more packages (delivery records).
Only JD self-operated orders usually have packages; most third-party orders
have none, because the seller ships them outside JD's logistics.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import List, Optional

PRICE_TOLERANCE = 0.01  # yuan; prices in the source are rounded to 1 fen


@dataclass(frozen=True)
class OrderLine:
    """One SKU inside an order.

    Invariants (checked on all 549,989 source lines):
        - final_unit_price == original_unit_price - (sum of the four per-unit
          discounts), within PRICE_TOLERANCE, for every line
        - non-gift lines: 0 < final_unit_price <= original_unit_price
        - gift lines: final_unit_price <= 0. The source gives 8,537 gift lines a
          small negative final price (discount spread onto a free item), so a
          gift line's ``amount`` is defined as 0: the customer pays nothing.
    """

    sku_id: str
    quantity: int
    original_unit_price: float
    final_unit_price: float
    total_discount_per_unit: float
    is_gift: bool

    @property
    def amount(self) -> float:
        """Money actually paid for this line (final price x quantity; 0 for gifts)."""
        if self.is_gift:
            return 0.0
        return self.final_unit_price * self.quantity

    def price_is_consistent(self) -> bool:
        """True if the line satisfies the price invariants above."""
        expected = self.original_unit_price - self.total_discount_per_unit
        if abs(expected - self.final_unit_price) > PRICE_TOLERANCE:
            return False
        if self.is_gift:
            return self.final_unit_price <= PRICE_TOLERANCE
        return 0 < self.final_unit_price <= self.original_unit_price + PRICE_TOLERANCE


@dataclass(frozen=True)
class Package:
    """One delivered package, with three timestamps (hour precision in the source).

    The expected timeline is ship_out_time <= arr_station_time <= arr_time.
    The source data breaks this in a few hundred rows, so it is checked by
    ``timeline_is_consistent`` instead of being enforced: inconsistent packages
    are kept (they still have a delivery time) but excluded from stage analysis.
    """

    package_id: str
    order_id: str
    ship_out_time: datetime
    arr_station_time: datetime
    arr_time: datetime

    def timeline_is_consistent(self) -> bool:
        return self.ship_out_time <= self.arr_station_time <= self.arr_time


@dataclass
class Order:
    """A JD order and everything we know about its fulfillment.

    Invariants:
        - every line and package belongs to this order_id
        - user_id, order_time, order_type, promise_days, dc_ori and dc_des are
          single values per order (verified on the source data: they never
          differ between lines of the same order)
        - promise_days is None when the source says "-" (no delivery promise)

    Definitions used throughout the system:
        - delivered_time: arrival time of the LAST package, because the customer
          has the whole order only when every package has arrived
        - valid delivery: delivered_time is not earlier than order_time. Five
          source orders break this; their delivery_days, total_hours and
          is_overdue are None, so they are left out of delivery statistics.
        - overdue: delivered at or after ``promise_deadline``, JD's own rule
          (MSOM 2020 data description, footnote 13):
            promise 1, ordered before 11:00   -> by the end of the same day
            promise 1, ordered 11:00-22:59    -> before 15:00 the next day
            promise 1, ordered 23:00 or later -> not covered by the rule; we
                treat it as the next day's morning order: by the end of the
                next day (our assumption)
            promise x > 1                     -> by the end of day t + x
          Not defined (None) if the order has no promise or no valid delivery.
    """

    order_id: str
    user_id: str
    order_time: datetime
    order_type: int  # 1 = JD self-operated, 2 = third-party seller
    promise_days: Optional[int]
    dc_ori: int  # warehouse (distribution center) the order ships from
    dc_des: int  # destination region
    lines: List[OrderLine] = field(default_factory=list)
    packages: List[Package] = field(default_factory=list)

    # ---- money -------------------------------------------------------------
    @property
    def amount(self) -> float:
        """Total paid for the order (gift lines contribute 0)."""
        return sum(line.amount for line in self.lines)

    # ---- delivery ----------------------------------------------------------
    @property
    def is_delivered(self) -> bool:
        return bool(self.packages)

    @property
    def delivered_time(self) -> Optional[datetime]:
        if not self.packages:
            return None
        return max(p.arr_time for p in self.packages)

    @property
    def has_valid_delivery(self) -> bool:
        """Delivered, and not (impossibly) delivered before it was ordered."""
        return self.delivered_time is not None and self.delivered_time >= self.order_time

    @property
    def delivery_days(self) -> Optional[int]:
        """Calendar days from order date to delivery date (0 = same day)."""
        if not self.has_valid_delivery:
            return None
        return (self.delivered_time.date() - self.order_time.date()).days

    @property
    def promise_deadline(self) -> Optional[datetime]:
        """First moment at which the delivery counts as late (exclusive bound).

        Deadlines fall on the hour, and arrival times are stored rounded down
        to the hour, so ``arrival >= deadline`` is exact: an arrival stored as
        14:00 (14:00-14:59) beats a 15:00 deadline, one stored as 15:00 does not.
        """
        if self.promise_days is None:
            return None
        day = datetime.combine(self.order_time.date(), datetime.min.time())
        if self.promise_days == 1:
            hour = self.order_time.hour
            if hour < 11:
                return day + timedelta(days=1)                 # end of today
            if hour < 23:
                return day + timedelta(days=1, hours=15)       # 15:00 tomorrow
            return day + timedelta(days=2)                     # end of tomorrow
        return day + timedelta(days=self.promise_days + 1)     # end of day t + x

    @property
    def is_overdue(self) -> Optional[bool]:
        if self.promise_days is None or not self.has_valid_delivery:
            return None
        return self.delivered_time >= self.promise_deadline

    @property
    def total_hours(self) -> Optional[float]:
        """Hours from order placement to delivery of the last package."""
        if not self.has_valid_delivery:
            return None
        return (self.delivered_time - self.order_time).total_seconds() / 3600

    @property
    def order_hour(self) -> datetime:
        """order_time rounded down to the hour, the precision of delivery times."""
        return self.order_time.replace(minute=0, second=0, microsecond=0)

    def stage_hours(self) -> Optional[dict]:
        """Hours spent in each fulfillment stage, using the last-arriving package.

        Stages: warehouse (order -> ship out), linehaul (ship out -> station),
        last_mile (station -> customer).

        Delivery timestamps are rounded down to the hour in the source, so an
        order placed at 10:35 and shipped at 10:50 shows ship_out 10:00. The
        warehouse stage is therefore measured from ``order_hour``, putting all
        three stages at the same hour precision (warehouse 0 = shipped within
        the hour of ordering). Comparing with the exact order_time instead
        would wrongly reject 19,002 of the fastest orders.

        Returns None if there is no package, the package timeline is out of
        order, or the package shipped in an hour before the order was placed.
        """
        if not self.packages:
            return None
        last = max(self.packages, key=lambda p: p.arr_time)
        if not last.timeline_is_consistent() or last.ship_out_time < self.order_hour:
            return None

        def hours(a: datetime, b: datetime) -> float:
            return (b - a).total_seconds() / 3600

        return {
            "warehouse": hours(self.order_hour, last.ship_out_time),
            "linehaul": hours(last.ship_out_time, last.arr_station_time),
            "last_mile": hours(last.arr_station_time, last.arr_time),
        }
