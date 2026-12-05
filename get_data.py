"""Download the JD.com MSOM 2020 dataset from Hugging Face and sanity-check it.

Usage:
    pip install huggingface_hub pandas
    python get_data.py            # core tables (about 105 MB)
    python get_data.py --clicks   # also the 920 MB click table

Files are saved into ./data/
"""

import sys
from pathlib import Path

import pandas as pd
from huggingface_hub import hf_hub_download

REPO_ID = "a6687543/MSOM_Data_Driven_Challenge_2020"
DATA_DIR = Path("data")

CORE_FILES = [
    "JD_order_data.csv",
    "JD_user_data.csv",
    "JD_delivery_data.csv",
    "JD_sku_data.csv",
    "JD_inventory_data.csv",
    "JD_network_data.csv",
]
CLICK_FILE = "JD_click_data.csv"


def download(filename: str) -> Path:
    """Download one file into DATA_DIR (skipped if it is already there)."""
    target = DATA_DIR / filename
    if target.exists():
        print(f"[skip] {filename} already downloaded")
        return target
    print(f"[download] {filename} ...")
    path = hf_hub_download(
        repo_id=REPO_ID,
        filename=filename,
        repo_type="dataset",
        local_dir=DATA_DIR,
    )
    return Path(path)


def check_table(path: Path) -> None:
    """Print row count, columns and the first rows of a small/medium table."""
    df = pd.read_csv(path)
    print(f"\n===== {path.name} =====")
    print(f"rows: {len(df):,}   columns: {len(df.columns)}")
    print("columns:", list(df.columns))
    print(df.head(3).to_string())


def check_orders(path: Path) -> None:
    """Extra checks on the orders table, the core of the project."""
    df = pd.read_csv(path)
    print("\n===== orders: extra checks =====")
    print(f"order lines (rows):  {len(df):,}")
    print(f"distinct order_ID:   {df['order_ID'].nunique():,}")
    print(f"distinct user_ID:    {df['user_ID'].nunique():,}")
    print(f"order_date range:    {df['order_date'].min()}  ->  {df['order_date'].max()}")
    print("missing values per column:")
    print(df.isna().sum()[df.isna().sum() > 0].to_string() or "  none")


def count_clicks(path: Path) -> None:
    """Count rows of the large click table in chunks, without loading it whole."""
    total = 0
    for chunk in pd.read_csv(path, chunksize=1_000_000):
        total += len(chunk)
    print(f"\n===== {path.name} =====")
    print(f"rows: {total:,}")


def main() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    paths = {name: download(name) for name in CORE_FILES}

    for name in CORE_FILES:
        check_table(paths[name])
    check_orders(paths["JD_order_data.csv"])

    if "--clicks" in sys.argv:
        count_clicks(download(CLICK_FILE))
    else:
        print("\n(click table skipped; run with --clicks to download it, 920 MB)")


if __name__ == "__main__":
    main()
