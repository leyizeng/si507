# JD Fulfillment Explorer

Delivery-time analysis of JD.com self-operated orders, March 2018.
SI 507 Fall 2026 capstone project.

Which orders arrived later than JD promised, which fulfillment stage was slow,
and what is it related to? The system answers these questions over 486,928
real orders, using a time-sorted index so that any date window is answered
without scanning the whole month.

## Setup

Requires Python 3.9 or newer.

```
pip install -r requirements.txt
python get_data.py
```

`get_data.py` downloads the JD.com MSOM 2020 dataset (about 105 MB) from
Hugging Face into `data/` and prints a check of every table.
Add `--clicks` to also download the 920 MB click table.

## Run the tests

```
pytest --require-data -rs
```

Expected: `44 passed`. One test checks the real data (all 486,928 orders load,
the price invariant holds on every line, and a real day's query matches a full
scan). `--require-data` makes that test fail if `data/` is missing; plain
`pytest` would skip it instead (`43 passed, 1 skipped`), so check that nothing
was skipped.

## Reproduce the timing evidence

```
python benchmark.py
```

Times the time index against a linear scan at six data sizes and four window
widths; writes `benchmark_results.csv` (takes about a minute).

## Use the interface

The Streamlit app (opens in your browser; first load takes about 30 seconds):

```
streamlit run app.py
```

The command-line interface:

```
python cli.py summary
python cli.py overdue --start 2018-03-08 --end 2018-03-09
python cli.py overdue --start 2018-03-08 --end 2018-03-09 --dc 4
python cli.py order fea09b4ee6
python cli.py stages --region same
python cli.py value
```

Dates are `YYYY-MM-DD`; `--start` is included and `--end` is not.

## Files

| File | Purpose |
|---|---|
| `SPEC.md` | What the system claims, the data contract, the DS&A decision, the falsification line |
| `AI_LOG.md` | Log of every session that used an LLM |
| `jdfx/models.py` | Domain classes: `Order`, `OrderLine`, `Package` |
| `jdfx/loader.py` | Reads and cleans the CSV files |
| `jdfx/index.py` | `TimeIndex` (sorted + binary search), linear-scan baseline, `OrderStore` |
| `jdfx/stats.py` | Summary counts and the overdue rate |
| `app.py` | Streamlit interface: overview page and three drill-down pages |
| `jdfx/dashboard.py` | Data behind the Streamlit pages (no UI code, tested) |
| `jdfx/analysis.py` | Stage bottlenecks, overdue attribution, order value vs. delivery time |
| `cli.py` | Command-line interface |
| `tests/` | pytest suite |
| `benchmark.py`, `benchmark_results.csv` | Timing evidence for the DS&A decision |
| `get_data.py` | Downloads and checks the data |

## Data source

JD.com, *Transaction-Level Data for the 2020 MSOM Data Driven Research Challenge*,
Manufacturing & Service Operations Management 26(1), 2024. Mirror used:
https://huggingface.co/datasets/a6687543/MSOM_Data_Driven_Challenge_2020
(all rights reserved by JD.com; used here for non-commercial coursework).
