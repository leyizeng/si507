# AI_LOG

One entry per session in which an LLM was used.

## 2026-12-04 to 2026-12-05 — Claude (Anthropic)

**Asked:** Read the SI 507 capstone requirements on Canvas and explain them; compare
public Chinese e-commerce datasets (UCI Online Retail II, JD MSOM 2018, Taobao
UserBehavior, Kuaishou KuaiRand, JDsearch) and recommend one; inspect the
downloaded JD data; ask me guiding questions to shape the project.

**Kept:** the JD MSOM 2018 dataset (it has real order and delivery timestamps,
which my time-window design needs; JDsearch has no absolute timestamps). The
three-stage split of delivery (warehouse / linehaul / last mile). Using the
`promise` field to define "overdue".

**Changed / my own decisions:**
- Choice of user: logistics analysts, out of the two directions I proposed
  (user operations vs. logistics).
- The three interaction modes: overdue orders by time and warehouse, the slowest
  stage, order value vs. delivery time.
- The consistency contract came from my answer about consistent results across
  dimensions; the model turned it into two checkable rules (index = brute force;
  per-warehouse counts sum to the total).
- Multi-package orders: I proposed splitting them into package rows; we settled
  on judging an order by its last package and testing that case explicitly.

**Asked:** Write the project skeleton: data download script, `Order`/`OrderLine`/
`Package` classes, `TimeIndex` and `OrderStore`, CLI, first tests, draft SPEC.md.

**Kept / changed:** *TODO — write here what you kept, what you rewrote, and why,
after reading the code.* Example worth recording: the real-data test first
failed on 8,537 gift lines with negative prices; the price invariant was
rewritten to match the data and a test was added for that case.
