"""Fit a GJR-GARCH(1,1) to the daily SPX closes once per fit date, value each row of an evaluation by filtered
historical simulation from its trade date, and score those rows block by block against the raw density on the same
rows and against stored corrections on the rows both hold. The model sees only closes up to the trade date.

Set what you want below and run this file. It reads the Yahoo close series under data/yahoo, the row tables and block
results of scripts/run_evaluation.py and the corrected rows of each correction in COMPARE_WITH. It writes the fits and
the daily state under outputs/garch/<RUN_NAME>/index/<SERIES_SYMBOL>/, the benchmark rows under
outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<RUN_NAME>/options/<roots folder>/rows/, and each block's results under
outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<RUN_NAME>/results/ again on every run. Stored trade dates are skipped.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from garch.run import run  # noqa: E402

# what to run
RUN_NAME = "gjr_fhs_v1"
EVALUATION_NAME = "pm_thetadata_yahoo"   # evaluation whose rows get a benchmark value; its closes score them
SOURCE_RUN = "svi_v2"                    # density run whose row table lists those rows
HISTORY_START = "2012-06-01"             # trade dates to compute
HISTORY_END = "2026-11-27"

# blocks to score, by trade date; each must already be scored for the raw source by scripts/run_evaluation.py;
# an empty list stores rows and scores nothing
BLOCKS = [
    ("2012-06-01", "2026-11-27"),
    ("2017-01-03", "2026-11-27"),
    ("2017-05-01", "2026-11-27"),
    ("2022-01-03", "2026-11-27"),
]

# stored corrections also compared on the rows both hold; empty list for none
COMPARE_WITH = ["beta_v1", "calendar_v1", "power_v1", "sharpe_v1", "power_g1", "power_g2", "power_g4"]

# model settings, saved with the run; changing one means a new RUN_NAME
SERIES_SYMBOL = "SPX"                    # the Yahoo close series under data/yahoo
SERIES_NAME = "daily"
FIRST_CLOSE = "1988-01-04"               # first close used; the first return ends on the next session
WINDOW_SESSIONS = None                   # None: every return since FIRST_CLOSE; a number: only the latest that many returns
REFIT = "monthly"                        # "monthly" or "once"
FIRST_FIT_DATE = "2012-06-01"            # first fit; with "once" the single fit date
SHOCKS = "historical"                    # "historical" or "normal"
PATHS = 100_000
SEED = 1988
DENSITY_GRID_STEP = 0.05                 # kernel density grid step, in bandwidths

# behaviour
WORKERS = 4                              # trade dates computed at once; 1 runs them one by one
OVERWRITE = False
FIGURES = True                           # figures of each block's results
DATA_DIR = REPO / "data"
OUTPUT_DIR = REPO / "outputs"

if __name__ == "__main__":
    run(data_dir=DATA_DIR, output_dir=OUTPUT_DIR, run_name=RUN_NAME, evaluation_name=EVALUATION_NAME,
        source_run=SOURCE_RUN, history_start=HISTORY_START, history_end=HISTORY_END, blocks=BLOCKS,
        compare_with=COMPARE_WITH,
        settings={
            "series_symbol": SERIES_SYMBOL,
            "series_name": SERIES_NAME,
            "first_close": FIRST_CLOSE,
            "window_sessions": WINDOW_SESSIONS,
            "refit": REFIT,
            "first_fit_date": FIRST_FIT_DATE,
            "shocks": SHOCKS,
            "paths": PATHS,
            "seed": SEED,
            "density_grid_step": DENSITY_GRID_STEP,
        },
        workers=WORKERS, overwrite=OVERWRITE, figures=FIGURES)
