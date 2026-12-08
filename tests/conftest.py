"""Shared pytest setup.

- Makes the project root importable when running `pytest` from the repo root.
- `real_data` fixture: tests that need the downloaded JD data use it. Without
  the data they are skipped, so the rest of the suite still runs anywhere.
  Run `pytest --require-data` to turn a missing dataset into a failure, so a
  green run proves the real data was loaded and checked.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


def pytest_addoption(parser):
    parser.addoption("--require-data", action="store_true",
                     help="fail, instead of skipping, tests that need data/ when it is missing")


@pytest.fixture
def real_data(request):
    from jdfx.loader import DATA_DIR, DELIVERY_FILE, ORDER_FILE
    missing = [name for name in (ORDER_FILE, DELIVERY_FILE) if not (DATA_DIR / name).exists()]
    if missing:
        message = f"real data missing ({', '.join(missing)}): run python get_data.py"
        if request.config.getoption("--require-data"):
            pytest.fail(message)
        pytest.skip(message)
    return DATA_DIR
