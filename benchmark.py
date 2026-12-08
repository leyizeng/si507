"""Benchmark: time index (binary search) vs. linear scan, at growing data sizes.

    python benchmark.py

Design:
    - Nested random samples of the orders: every smaller sample is part of the
      next larger one, so the only thing that changes between rows is n.
    - Four window widths: 1 hour, 1 day, 1 week, the whole month. The whole
      month is the worst case (k = n), where the index should lose its edge.
    - Every query runs 3 times; the median is reported, so one hiccup of the
      computer does not distort a number.

Writes benchmark_results.csv and prints a table for SPEC.md.
"""

from __future__ import annotations

import csv
import random
import statistics
import time
from datetime import datetime, timedelta

from jdfx.index import TimeIndex, linear_range
from jdfx.loader import load_orders

SIZES = [50_000, 100_000, 200_000, 300_000, 400_000, None]  # None = all orders
WINDOWS = {
    "1 hour": (datetime(2018, 3, 8, 20), timedelta(hours=1)),
    "1 day": (datetime(2018, 3, 8), timedelta(days=1)),
    "1 week": (datetime(2018, 3, 5), timedelta(days=7)),
    "whole month": (datetime(2018, 3, 1), timedelta(days=31)),
}
REPEATS = 3
SEED = 507


def median_ms(fn) -> float:
    times = []
    for _ in range(REPEATS):
        t0 = time.perf_counter()
        fn()
        times.append((time.perf_counter() - t0) * 1000)
    return statistics.median(times)


def main() -> None:
    orders = load_orders()
    random.Random(SEED).shuffle(orders)  # prefixes of a shuffled list are nested samples
    rows = []
    for size in SIZES:
        sample = orders if size is None else orders[:size]
        t0 = time.perf_counter()
        index = TimeIndex(sample)
        build_ms = (time.perf_counter() - t0) * 1000
        for name, (start, width) in WINDOWS.items():
            end = start + width
            k = len(index.range(start, end))
            assert k == len(linear_range(sample, start, end))  # same answer, or the timing is moot
            index_ms = median_ms(lambda: index.range(start, end))
            scan_ms = median_ms(lambda: linear_range(sample, start, end))
            rows.append({"n": len(sample), "window": name, "k": k, "build_ms": round(build_ms, 1),
                         "index_ms": round(index_ms, 3), "scan_ms": round(scan_ms, 2),
                         "speedup": round(scan_ms / index_ms, 1) if index_ms else None})
            print(f"n={len(sample):>7,}  {name:<11} k={k:>7,}  "
                  f"index {index_ms:8.3f} ms   scan {scan_ms:7.2f} ms   x{scan_ms / index_ms:7.1f}")

    with open("benchmark_results.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print("\nwrote benchmark_results.csv")


if __name__ == "__main__":
    main()
