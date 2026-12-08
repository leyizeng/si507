# SPEC: JD Fulfillment Explorer

*December 2026.*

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
| promise | promised delivery days | `"-"` → no promise (`None`); deadline rule below |
| quantity, original/final_unit_price, 4 discount columns | order value | `final = original − discounts` holds on every row |
| gift_item | free gift flag | 8,537 gift rows have a small negative final price; a gift line's paid amount is defined as 0 |

**`JD_delivery_data.csv`**: 293,229 packages for 293,204 orders.

| Field | Use | Cleaning / assumption |
|---|---|---|
| package_ID, order_ID | link to order | every order_ID exists in the order table |
| ship_out_time, arr_station_time, arr_time | stage boundaries | **hour precision only** (minutes always 0), so durations carry up to ±1 hour error |

**Field definitions** follow JD's own data description, *MSOM Research
Challenge (Jan 5, 2020)*, shipped with the dataset. It confirms that delivery
timestamps have hourly granularity, that `dc_des` is the warehouse nearest the
customer, and that delivery `type` is 1 for JD-owned (1P) orders and 0 for
third-party (3P) orders shipped by JD Logistics. It states that a gift's final
price is always 0; the data contradicts this in 8,537 rows (see `gift_item`).

**Overdue rule** (data description, footnote 13). An order is overdue if its
last package arrives at or after its deadline:

| promise | ordered | deadline |
|---|---|---|
| 1 | before 11:00 | end of the same day |
| 1 | 11:00–22:59 | 15:00 the next day |
| 1 | 23:00 or later | end of the next day — **our assumption**: the rule does not cover these 8,447 orders, so they are treated as the next morning's orders |
| x > 1 | any time | end of day t + x |

Deadlines fall on the hour and arrival times are stored rounded down to the
hour, so the comparison is exact. Under this rule 13.8% of judged orders are
overdue; a looser "by the end of day t + promise" rule would give 7.7%.

**Coverage and known problems.**
- Only 60% of orders have a delivery record: 99% of type 1 (JD self-operated)
  orders, but only 20% of type 2 (third-party) orders, whose sellers mostly ship
  outside JD logistics. **Delivery results therefore describe JD's own logistics.**
- 22 orders have more than one package. An order counts as delivered when its
  **last** package arrives.
- **5 orders are delivered before they were placed.** They are excluded from
  delivery time and overdue statistics (`has_valid_delivery` is False), rather
  than counted as on time.
- **507 packages arrive at the customer before reaching the station.** Their
  final arrival time is kept for overdue analysis, but they are excluded from
  stage analysis.
- **Hour precision and the warehouse stage.** Delivery times are rounded down to
  the hour, so 19,002 orders appear to ship out before they were ordered (an
  order at 10:35 shipped at 10:50 is stored as shipped at 10:00). Every one of
  them ships in the same hour as the order. The warehouse stage is therefore
  measured from the order time rounded down to the hour; warehouse = 0 means
  shipped within the hour. Comparing against the exact order time would silently
  drop the fastest 6.5% of orders and bias the warehouse stage upward.
- In total 521 delivered orders are excluded from stage analysis.

## 3. DS&A decision

**Chosen:** a list of orders sorted by `order_time`, queried with binary search
(`bisect`); one such index over all orders and one per warehouse.
**Alternative:** a linear scan that checks every order.

| Operation | Sorted index | Linear scan |
|---|---|---|
| build | O(n log n), once at start-up | none |
| orders in a time window | O(log n + k) | O(n) |
| overdue orders in a window from one warehouse | O(log m + k), m = that warehouse's orders | O(n) |
| overdue counts per warehouse in a window | O(W log m + k), W = 56 warehouses | O(n) |
| one order by ID | O(1) average, via a dict | O(n) |

k is the number of orders inside the window, not the number found overdue: the
overdue filter checks every order in the window.

**Why it matters.** Every interaction mode starts from a time window, and the
analyst runs many of them (each day of the month, each warehouse). The scan
cost does not depend on the window size; the index cost does.

**Where the two do not differ.** In the worst case the window covers the whole
month, so k = n and both are O(n). The index pays off only when k is much
smaller than n: one day is about 1/31 of the orders, one hour about 1/744. Measured
below.

A dict keyed by order ID cannot replace the index: it has no ordering, so a
window query through it is still O(n).

**Evidence** (`python benchmark.py`; nested random samples, median of 3 runs,
times in ms; full results in `benchmark_results.csv`):

| n | 1 hour: index / scan | 1 day: index / scan | 1 week: index / scan | whole month: index / scan |
|---|---|---|---|---|
| 50,000 | 0.003 / 4.0 | 0.006 / 3.8 | 0.03 / 4.1 | 0.34 / 4.6 |
| 100,000 | 0.002 / 8.2 | 0.012 / 8.0 | 0.11 / 8.2 | 0.77 / 8.9 |
| 200,000 | 0.002 / 19.1 | 0.024 / 19.8 | 0.33 / 22.1 | 1.71 / 23.5 |
| 486,928 | 0.004 / 60.8 | 0.12 / 71.4 | 1.59 / 73.5 | 4.24 / 54.5 |

- The scan grows in proportion to n (about 4 ms → 60–70 ms as n grows tenfold),
  whatever the window: O(n).
- For a 1-hour window the index stays near 0.003 ms at every n: the binary
  search is O(log n) and k is small.
- The index time grows with k, not n (1 hour < 1 day < 1 week < month): the
  O(k) part is copying the matching orders out.
- Worst case, whole month (k = n): both are O(n), as stated above, yet the
  index is still about 13× faster. That gap is a constant factor, not a
  complexity difference: slicing a list is one memory copy done in C, while
  the scan runs a Python comparison per order.
- Machine-independent check: `test_range_query_makes_logarithmic_comparisons`
  counts the comparisons a query makes and requires at most 2·(⌈log2(n+1)⌉+1).
  A linear search passes every correctness test but fails this one.

**Window semantics.** Every window is half-open, `start ≤ order_time < end`, so
that consecutive daily windows cover every order exactly once.

## 3b. Analysis methods

- **Percentiles, not means.** Delivery times are right-skewed (median about
  24 h, maximum over 600 h), so warehouses are compared on P50 (the typical
  order) and P90 (the slow tail).
- **Benchmark.** Each stage is compared with its network-wide P50 (warehouse
  2 h, linehaul 16 h, last mile 4 h); a warehouse's value is reported as a
  multiple of it.
- **Small warehouses.** All 56 warehouses are ranked; the 3 with fewer than 200
  orders with measurable stages are flagged `low_sample` and should not be used
  for statistical comparison.
- **Overdue attribution (heuristic).** For each overdue order, the stage with
  the largest excess over its network P50 is counted. This is a diagnostic
  signal, not a proven cause: a warehouse stage 10 h above normal does not show
  that the order would have been on time with a normal warehouse, because the
  promise, the distance and the other stages also matter.
- **Order value.** Judged orders are cut into 5 equal-count bins by amount
  (bins fixed before looking at delivery times), then split into same-region
  and cross-region shipping, because distance could confound any value effect.
  Bins are compared with Kruskal-Wallis and reported with effect size ε².
  With ~290k orders every difference is "significant" (p < 1e-270), so the
  effect size decides: ε² is 0.008 (same region) and 0.011 (cross region), a
  small rank-based effect. ε² describes how far the delivery-time ranks differ
  between value groups; it is not the share of variance in hours explained by
  order value, and it does not show that order value affects delivery.

## 4. Falsification line

If, for any time window, the overdue orders returned by the time index differ
from a brute-force scan of all orders, or the per-warehouse overdue counts do
not sum to the window total, the system's consistency contract is broken.

Checked by `tests/test_index.py`: `test_range_matches_linear_scan_on_random_windows`
and `test_overdue_by_warehouse_sums_to_total`.

## 5. Guarantees and limits

**Guaranteed:** query results equal a brute-force scan; daily windows partition
the month; per-warehouse counts add up to the total.

**Not guaranteed:** stage durations are exact (hour-precision source data, so
each stage carries up to about 1 hour of error);
delivery findings apply to third-party sellers; any relation between order value
and delivery time is causal.
