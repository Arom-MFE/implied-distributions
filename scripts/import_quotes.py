"""Store option quotes from your own CSV or Parquet files in data/, as the density step reads them.

Set what you want below and run this file. Sessions already stored are skipped.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from datapull import show_inventory  # noqa: E402
from ingest.option_quotes import run  # noqa: E402

# what to import
SOURCE = REPO / "my_data" / "quotes.csv"   # one CSV or Parquet file, or a folder of them
ROOT = "SPXW"                    # an option root of the root table in datapull/roots.py
TIME_OF_DAY = "close"            # when the quotes were taken: "close", "open" or "HH:MM" Eastern
MAX_DTE = 730                    # calendar days; contracts expiring later are left out

# the file's column for each of ours
COLUMNS = {
    "date": "quote_date",        # the session the quote belongs to
    "expiration": "expiration",
    "strike": "strike",
    "right": "right",
    "bid": "bid",
    "ask": "ask",
    "timestamp": None,           # the quote's own time; None when the file has none: every quote takes the snapshot time
    "root": None,                # the file's root column; other roots are left out and counted; None when it holds one root
}
CALL_LABEL = "C"                 # how the file writes a call and a put
PUT_LABEL = "P"
STRIKE_DIVISOR = 1               # 1000 when the file gives strikes in thousandths
TIMESTAMP_ZONE = "America/New_York"   # zone of the file's quote times when they carry none

# behaviour
OVERWRITE = False
DATA_DIR = REPO / "data"

if __name__ == "__main__":
    run(data_dir=DATA_DIR, source=SOURCE, root=ROOT, time_of_day=TIME_OF_DAY, max_dte=MAX_DTE, columns=COLUMNS,
        call_label=CALL_LABEL, put_label=PUT_LABEL, strike_divisor=STRIKE_DIVISOR, timestamp_zone=TIMESTAMP_ZONE,
        overwrite=OVERWRITE)
    show_inventory(DATA_DIR)
