# SPEC: JD Fulfillment Explorer

*Draft, December 2026. Sections marked TODO are filled in as the build continues.*

## 1. What the system claims to do

For JD.com orders placed in March 2018, the system finds orders that arrived
later than JD promised, splits each delivery into three stages, and lets a
logistics analyst explore them by time window, by warehouse, and by order value.

- **Input:** JD's order table and delivery table (CSV), plus a query: a time
  window, optionally a warehouse, or an order ID.
- **Output:** the matching orders, overdue counts, and stage durations in hours.

Stages of one delivery:

| Stage | From → to | Who is responsible |
|---|---|---|
| warehouse | order placed → ship out | JD warehouse (pick and pack) |
| linehaul | ship out → arrive at delivery station | transport |
| last_mile | delivery station → customer | courier |

## 2. Data contract

**Source.** JD.com MSOM 2020 dataset, Hugging Face mirror
`a6687543/MSOM_Data_Driven_Challenge_2020`. Downloaded by `get_data.py`.

**`JD_order_data.csv`**: 549,989 rows, one per (order, SKU); 486,928 distinct orders.

| Field | Use | Cleaning / assumption |
|---|---|---|
| order_ID | key | one order spans 1 to 39 rows |
| user_ID, type, promise, dc_ori, dc_des, order_time | order attributes | verified identical on every row of the same order |
| order_time | time index key | two formats in the source, `...:25.0` and `...:25`; both parsed |
| promise | promised delivery days | `"-"` → no promise (`None`) |
| quantity, original/final_unit_price, 4 discount columns | order value | `final = original − discounts` holds on every row |
| gift_item | free gift flag | 8,537 gift rows have a small negative final price; a gift line's paid amount is defined as 0 |

**`JD_delivery_data.csv`**: 293,229 packages for 293,204 orders.

| Field | Use | Cleaning / assumption |
|---|---|---|
| package_ID, order_ID | link to order | every order_ID exists in the order table |
| ship_out_time, arr_station_time, arr_time | stage boundaries | **hour precision only** (minutes always 0), so durations carry up to ±1 hour error |

**Coverage and known problems.**
- Only 60% of orders have a delivery record: 99% of type 1 (JD self-operated)
  orders, but only 20% of type 2 (third-party) orders, whose sellers mostly ship
  outside JD logistics. **Delivery results therefore describe JD's own logistics.**
- 22 orders have more than one package. An order counts as delivered when its
  **last** package arrives.
- 507 packages arrive at the customer before reaching the station, and 5 orders
  arrive before they were placed. They are kept for overdue analysis (only
  `arr_time` matters there) but excluded from stage analysis.

## 3. DS&A decision

**Chosen:** a list of orders sorted by `order_time`, queried with binary search
(`bisect`); one such index over all orders and one per warehouse.
**Alternative:** a linear scan that checks every order.

| Operation | Sorted index | Linear scan |
|---|---|---|
| build | O(n log n), once at start-up | none |
| orders in a time window | O(log n + k) | O(n) |
| overdue orders in a window from one warehouse | O(log m + k), m = that warehouse's orders | O(n) |
| one order by ID | O(1) via a dict | O(n) |

**Why it matters.** Every interaction mode starts from a time window, and the
analyst runs many of them (each day of the month, each warehouse). The scan
cost does not depend on the window size; the index cost does. *TODO: timing
table at several data sizes (n = 50k, 100k, 250k, 487k, and click data).*

A dict keyed by order ID cannot replace the index: it has no ordering, so a
window query through it is still O(n).

**Window semantics.** Every window is half-open, `start ≤ order_time < end`, so
that consecutive daily windows cover every order exactly once.

## 4. Falsification line

If, for any time window, the overdue orders returned by the time index differ
from a brute-force scan of all orders, or the per-warehouse overdue counts do
not sum to the window total, the system's consistency contract is broken.

Checked by `tests/test_index.py`: `test_range_matches_linear_scan_on_random_windows`
and `test_overdue_by_warehouse_sums_to_total`.

## 5. Guarantees and limits

**Guaranteed:** query results equal a brute-force scan; daily windows partition
the month; per-warehouse counts add up to the total.

**Not guaranteed:** stage durations are exact (hour-precision source data);
delivery findings apply to third-party sellers; any relation between order value
and delivery time is causal.
