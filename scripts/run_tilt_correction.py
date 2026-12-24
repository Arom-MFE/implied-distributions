"""Hold a price of risk fixed, or learn it on each fit date from the training sample's expiries settled before it, and
correct every raw row with the price in force, by the capped power tilt q(K) exp(g min(k, c)) / M or by the Sharpe
shift z - L sqrt(years to expiry), then score the corrected rows block by block against the raw density on the same
rows and against other stored corrections on the rows both correct.

Set what you want below and run this file. It reads the row tables and block results of scripts/run_evaluation.py, for
the power tilt also the slices of SOURCE_RUN under outputs/rnd/, and the corrected rows of each correction in
COMPARE_WITH. It writes the fit, the row parameters and the corrected rows under
outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<CORRECTION_NAME>/options/<roots folder>/ and each block's results
under outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<CORRECTION_NAME>/results/ again on every run. The roots are
those of the evaluation, read from its stored rows; the roots folder joins them with underscores.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from correction.run_tilt import run  # noqa: E402

# what to correct
EVALUATION_NAME = "pm_thetadata_yahoo"
SOURCE_RUN = "svi_v2"                  # density run whose fitted row table is corrected
HISTORY_START = "2012-06-01"
HISTORY_END = "2026-11-27"

# correction settings, saved with the fits and the rows; changing one means a new CORRECTION_NAME
CORRECTION_NAME = "power_v1"
METHOD = "power"                       # "power" (tilt by risk aversion) or "sharpe" (shift by a Sharpe ratio)
PRICE_OF_RISK = "learned"              # "learned", or a number held fixed: power risk aversion g, sharpe ratio per year
REFIT = "monthly"                      # "monthly" or "once"; a fixed price needs "once"
FIRST_FIT_DATE = "2017-05-01"          # first fit date; rows traded before it are not corrected
TRAINING_SAMPLE = "strict"             # learned only: "strict" or "extended", the rows a fit learns from
MIN_TRAINING_ROWS = 50                 # learned only: fewer closed training rows leave the fit unused
CAP = "last_quote"                     # power only: cap at the last quoted strike, or a level between 0.5 and 1
SEARCH_LIMIT = 15.0                    # power, learned only: risk aversion searched from 0 to this
SEARCH_STEP = 0.05                     # power, learned only: grid step; SEARCH_LIMIT is a whole number of steps
SESSIONS_PER_YEAR = 252                # sharpe only: sessions in the year of the Sharpe ratio

# blocks to score, by trade date; each must already be scored for the raw source by scripts/run_evaluation.py
BLOCKS = [
    ("2017-05-01", "2026-11-27"),
    ("2022-01-03", "2026-11-27"),
]

# stored corrections to compare with, on the rows both correct
COMPARE_WITH = ["beta_v1", "calendar_v1"]

# figures of each block's results
FIGURES = True

# behaviour
OUTPUT_DIR = REPO / "outputs"

if __name__ == "__main__":
    run(output_dir=OUTPUT_DIR, evaluation_name=EVALUATION_NAME, source_run=SOURCE_RUN, history_start=HISTORY_START,
        history_end=HISTORY_END, correction_name=CORRECTION_NAME, method=METHOD,
        settings={
            "price_of_risk": PRICE_OF_RISK,
            "refit": REFIT,
            "first_fit_date": FIRST_FIT_DATE,
            "cap": CAP,
            "sessions_per_year": SESSIONS_PER_YEAR,
            "training_sample": TRAINING_SAMPLE,
            "min_training_rows": MIN_TRAINING_ROWS,
            "search_limit": SEARCH_LIMIT,
            "search_step": SEARCH_STEP,
        },
        blocks=BLOCKS, compare_with=COMPARE_WITH, figures=FIGURES)
