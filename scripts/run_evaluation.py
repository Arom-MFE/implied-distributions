"""Place each expiry's index close inside the density stored for it, then score the densities block by block.

Set what you want below and run this file. Stored closes under outputs/closes/index/<INDEX_SYMBOL>/<CLOSES_NAME>/ are
kept; the row tables under outputs/evaluation/<EVALUATION_NAME>/<source>/options/<roots folder>/rows/ and each block's
results under outputs/evaluation/<EVALUATION_NAME>/<source>/results/ are written again on every run. The roots folder
is ROOTS in the order of the root table, joined with underscores, e.g. SPXW_SPXPM_SPXQ.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from evaluation.run import run  # noqa: E402

# what to score
EVALUATION_NAME = "pm_thetadata_yahoo"
SOURCE_RUN = "svi_v2"                    # density store to score
ROOTS = ["SPXW", "SPXPM", "SPXQ"]        # PM-settled S&P 500 roots scored together
INDEX_SYMBOL = "SPX"
HISTORY_START = "2012-06-01"
HISTORY_END = "2026-11-27"
BLOCKS = [                               # by trade date
    ("2012-06-01", "2026-11-27"),
    ("2017-01-03", "2026-11-27"),
    ("2017-05-01", "2026-11-27"),
    ("2022-01-03", "2026-11-27"),
]

# closes, saved with the closes set; changing the sources or the excluded closes means a new CLOSES_NAME
CLOSES_NAME = "thetadata_yahoo"
CLOSE_SOURCES = [                        # priority order: the first source with a close is used
    ("options", "SPXW", "greeks_eod"),
    ("index", "SPX", "eod"),
    ("yahoo", "SPX", "daily"),
]
EXCLUDED_CLOSES = []                     # closes left out of the set after scripts/check_closes.py

# sample rules, saved with the rows; changing one means a new EVALUATION_NAME
MAX_PARITY_RMSE_OVER_FORWARD = 0.0025    # share of the forward
MAX_RMS_VOL_ERROR_PCT = 3                # vol points
MAX_ABS_VARIANCE_GAP_PCT = 15            # percent
MIN_DISCOUNT = 0.9
MIN_SHARE_OK_PER_SESSION = 0.70
EXCLUDED_SESSIONS = ["2026-06-26"]       # trade dates left out by hand
MAX_CALENDAR_DAYS = 365
POSITION_CLIP = 1e-6

# measures, saved with each block's results
HEADLINE_DISTANCES = [1, 5, 10, 21, 42, 63, 126]    # trading days
TAIL_SIZES = [0.05, 0.10]
CONFIDENCE_LEVEL = 0.95
CLOSED_DAYS_SPLIT_UP_TO = 4            # largest distance split by closed days
MIN_EXPECTED_PER_BUCKET = 30
MAX_BUCKETS = 20
CHART_BUCKETS = 10
RELIABLE_CALENDAR_DAYS = 180           # marked in the figures only

# behaviour
DATA_DIR = REPO / "data"
OUTPUT_DIR = REPO / "outputs"
FIGURES = True

if __name__ == "__main__":
    run(data_dir=DATA_DIR, output_dir=OUTPUT_DIR, evaluation_name=EVALUATION_NAME, source_run=SOURCE_RUN,
        roots=ROOTS, index_symbol=INDEX_SYMBOL, history_start=HISTORY_START, history_end=HISTORY_END,
        closes_name=CLOSES_NAME, close_sources=CLOSE_SOURCES, excluded_closes=EXCLUDED_CLOSES,
        rules={
            "max_parity_rmse_over_forward": MAX_PARITY_RMSE_OVER_FORWARD,
            "max_rms_vol_error_pct": MAX_RMS_VOL_ERROR_PCT,
            "max_abs_variance_gap_pct": MAX_ABS_VARIANCE_GAP_PCT,
            "min_discount": MIN_DISCOUNT,
            "min_share_ok_per_session": MIN_SHARE_OK_PER_SESSION,
            "excluded_sessions": EXCLUDED_SESSIONS,
            "max_calendar_days": MAX_CALENDAR_DAYS,
        },
        position_clip=POSITION_CLIP,
        blocks=BLOCKS,
        measure_settings={
            "headline_distances": HEADLINE_DISTANCES,
            "tail_sizes": TAIL_SIZES,
            "confidence_level": CONFIDENCE_LEVEL,
            "closed_days_split_up_to": CLOSED_DAYS_SPLIT_UP_TO,
            "min_expected_per_bucket": MIN_EXPECTED_PER_BUCKET,
            "max_buckets": MAX_BUCKETS,
            "chart_buckets": CHART_BUCKETS,
            "reliable_calendar_days": RELIABLE_CALENDAR_DAYS,
        },
        figures=FIGURES)
