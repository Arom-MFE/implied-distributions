"""Compare each listed source's index close with the spot implied by that day's option forwards, session by session.

Set what you want below and run this file. It reads the stored closes sources and the slices of scripts/run_rnd.py,
changes nothing stored, and writes one table to outputs/closes/checks/<INDEX_SYMBOL>_<SOURCE_RUN>_<roots folder>.csv,
replacing the file of an earlier run.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from evaluation.close_check import run  # noqa: E402

# what to check
SOURCE_RUN = "svi_v2"                    # density run whose forwards give the implied spot
ROOTS = ["SPXW", "SPXPM", "SPXQ"]        # PM-settled S&P 500 roots
INDEX_SYMBOL = "SPX"
START = "2012-06-01"
END = "2026-11-27"
# the sources of scripts/run_evaluation.py, in its order
CLOSE_SOURCES = [("options", "SPXW", "greeks_eod"), ("index", "SPX", "eod"), ("yahoo", "SPX", "daily")]
SHOWN_LARGEST = 15                       # largest deviations printed per source

# behaviour
DATA_DIR = REPO / "data"
OUTPUT_DIR = REPO / "outputs"

if __name__ == "__main__":
    run(data_dir=DATA_DIR, output_dir=OUTPUT_DIR, source_run=SOURCE_RUN, roots=ROOTS, index_symbol=INDEX_SYMBOL,
        start=START, end=END, close_sources=CLOSE_SOURCES, shown_largest=SHOWN_LARGEST)
