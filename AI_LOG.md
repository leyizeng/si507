# AI_LOG

Claude was used as a development collaborator and generated most of the code. This log documents the tasks, design decisions, revisions, and evaluations throughout the project.

## 2026-12-04 — Requirements, choice of data

**Asked:** Explain the capstone requirements, compare my two pre-proposal ideas, and identify accessible datasets.

**Kept:** The e-commerce project over the Ticketmaster project due to data accessibility and API limitations.

**Changed / my decisions:** I rejected UCI Online Retail II because the data was outdated and explored more recent Chinese e-commerce datasets. JDsearch was unsuitable for the intended time-window queries. I selected the JD.com MSOM 2020 dataset (March 2018) because it provides order times, prices, delivery timestamps, and seven related tables.

## 2026-12-04 to 12-05 — Shaping the project through guided questions

**Asked:** Explain the dataset and guide me through defining the target users, research questions, and system functionality.

**Kept / Decisions**
- Target logistics analysts and combine order and delivery records.
- Use a time-based index alongside order-ID lookup.
- Divide fulfillment into warehouse, linehaul, and last-mile stages.
- Retain the 22 multi-package orders and determine order completion using the last delivered package.
- Explore overdue orders, delivery-stage bottlenecks, and the relationship between order value and delivery time.

- **Core contract:** results must be consistent whatever dimension you query by.
  Claude turned this into two checkable rules: indexed results equal a brute-force scan, and per-warehouse counts sum to the window total. These are the falsification line.

## 2026-12-05 — Project skeleton

**Asked:** Write the download script, the `Order` / `OrderLine` / `Package` classes, `TimeIndex` and `OrderStore`, a CLI, first tests, and drafts of SPEC.md and README.md.

**Kept:** the structure (models / loader / index / CLI / tests), the half-open time windows, and the brute-force comparison tests.

**Changed:** the first real-data run failed the price test on 8,537 gift lines with negative prices, contradicting the assumption (and, as found later, JD's own documentation) that gifts cost 0. The invariant was rewritten to match the data and a test was added for it.

## 2026-12-05 — My code review and the fixes

**Asked:** I read the code (`models.py`, `index.py`, tests) and reported three problems; asked Claude to fix them.

**Changed / Decisions:**
1. The stated complexities were not exact. Fix: the linear scan no longer sorts its result (so it is truly O(n)); SPEC now explains that k is the window size, and that at k = n both approaches are O(n).
2. Five orders are delivered before they were placed and were counted as on time. Fix: `has_valid_delivery`; they are excluded from overdue statistics.
   I decided that the 507 packages with out-of-order stage times stay in the overdue analysis, since their final arrival time is still usable.
3. `len(judged) == 0` would crash the summary. Fix: `jdfx/stats.py`, which returns no rate instead of dividing by zero, plus a test on empty input.

**Found by Claude while checking my point 2:** Claude identified 19,002 apparent early shipments caused by hour-level timestamp precision. Measuring the warehouse stage from the order hour retained these records instead of excluding approximately 6.5% of orders.

## 2026-12-05 — Analysis methods

**Asked:** How to compare warehouses professionally. I suggested an overall mean, a benchmark, or the distribution.

**Kept:** P50 and P90 instead of means (the data is right-skewed); the network median as the benchmark; Kruskal–Wallis with an effect size, because with ~290k orders every difference is "significant".

**My decisions:**
- Rank all 56 warehouses, flag small samples, and exclude them only from statistical comparisons.
- Compare same-region and cross-region shipments separately.
- Divide order values into five equal-frequency groups.

**Findings:**
Linehaul had the longest duration, while the warehouse stage was the largest contributor under the overdue attribution method. Warehouse median duration increased from two to three hours on peak days. Seller type, rather than carrier type, helped explain differences across order values. Separate regional comparisons identified warehouse 41 as a relatively slow local warehouse.

## 2026-12-05 — JD's data description and the overdue rule

**Asked:** I asked Claude to read JD's official data description.

**Kept:** field meanings confirmed from the document (hour-precision timestamps, delivery `type` 1 = JD-owned, 0 = third-party, `dc_des` = nearest warehouse).

**My decisions:**
- Replace our own lenient overdue rule with JD's official promise rule. The overdue rate went from 7.7% to 13.8%.
- Orders placed after 23:00 are not covered by the rule. Claude suggested excluding them; I decided to roll them over to the next day, since the rule's intent is clear.

## 2026-12-06 — Streamlit interface

**Asked:** Build the Streamlit dashboard.

**Decisions:** the home page shows the key number of each interaction mode; clicking opens a detail page with filters; a magnifier button on each number is the entry point. Claude added an order-ID search box on the home page (dict lookup) and a panel that times the index against a linear scan live.

**Kept:** Claude's order-ID search and live index-versus-scan comparison. Separated analytical computation in jdfx/dashboard.py from interface layout in app.py to support independent testing.

## 2026-12-06 — Benchmark

**Asked:** Explain algorithm complexity and design an experiment comparing indexed retrieval with linear scanning.

**My design:** test all data sizes; test each window width separately; repeat each measurement 3 times. 
Claude implemented it with nested random samples and the median of 3 runs, and added a machine-independent test that counts binary-
search comparisons.

**Result I did not expect:** for the whole-month window (worst case, both O(n)) the index is still about 13× faster. That is a constant factor (one C-level list copy vs. a Python comparison per order), not a complexity difference.
