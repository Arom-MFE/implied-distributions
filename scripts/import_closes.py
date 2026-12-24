"""Store a daily close series from your own CSV or Parquet file in data/, as the evaluation and the benchmark read it.

Set what you want below and run this file. A series already stored is kept unless OVERWRITE is set.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from datapull import show_inventory  # noqa: E402
from ingest.close_series import run  # noqa: E402

# what to import
SOURCE = REPO / "my_data" / "closes.csv"   # one CSV or Parquet file
SYMBOL = "SPX"                   # the index the option roots settle on
SERIES_NAME = "daily"            # the evaluation reads the series called "daily"

# the file's column for each of ours
COLUMNS = {"date": "date", "close": "close"}

# behaviour
OVERWRITE = False                # True replaces a stored series
DATA_DIR = REPO / "data"

if __name__ == "__main__":
    run(data_dir=DATA_DIR, source=SOURCE, symbol=SYMBOL, series_name=SERIES_NAME, columns=COLUMNS, overwrite=OVERWRITE)
    show_inventory(DATA_DIR)
