"""Find the price of risk the closes ask for by group of rows: the power risk aversion and the Sharpe ratio, the
premium each density implies against the one realised, the variance ratio, and the gain at every price of risk, all
with bands from a block bootstrap over trade dates.

Set what you want below and run this file. It reads the stored rows of the raw source and their slices, the row
parameters of each power run in POWER_RUNS, and the confidence level of the raw source's results for each block from
scripts/run_evaluation.py. It writes price_of_risk.csv, premium.csv, variance_ratio.csv, gain_by_price.csv and
_spec.json of each block under outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<STUDY_NAME>/results/<start>_<end>/
again on every run. A block stored with other settings stops the run before anything is computed.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from study.run_risk_price import run  # noqa: E402

# what to study
EVALUATION_NAME = "pm_thetadata_yahoo"
SOURCE_RUN = "svi_v2"                  # density run whose fitted rows are the raw density
STUDY_NAME = "risk_price_v1"           # saved with each block's results; changing a setting means a new name
POWER_RUNS = ["power_g1", "power_g2", "power_g4", "power_v1"]  # power tilts whose premium and variance are compared
SAMPLE = "strict"                      # "strict" or "extended", the rows studied

# power risk aversion searched from 0 to SEARCH_LIMIT
CAP = "last_quote"                     # log cap of the tilt: "last_quote" or a level strictly between 0.5 and 1
SEARCH_LIMIT = 15.0                    # largest risk aversion searched
SEARCH_STEP = 0.05                     # grid step; the limit must be a whole number of steps

# Sharpe ratio per year of sessions, its gain curve drawn from 0 to SHARPE_LIMIT
SESSIONS_PER_YEAR = 252                # sessions in one year of the Sharpe ratio's scale
SHARPE_LIMIT = 1.5                     # largest Sharpe ratio of the gain curve
SHARPE_STEP = 0.05                     # grid step; the limit must be a whole number of steps

# groups of rows: distances in sessions to expiry, and volatility groups of trade dates
CORE_DISTANCES = [1, 5, 10, 21, 42, 63, 126]                     # each distance alone
DISTANCE_BUCKETS = [(1, 5), (6, 21), (22, 63), (64, 126), (127, 252)]  # each from low to high; all spans them
VOL_REFERENCE_DISTANCE = 21            # a date's volatility is the atm vol of its row nearest this distance
VOL_GROUPS = 3                         # trade dates ranked by that volatility and cut into this many equal groups

# blocks of trade dates; each must already be scored for the raw source by scripts/run_evaluation.py
BLOCKS = [
    ("2012-06-01", "2026-11-27"),
    ("2017-05-01", "2026-11-27"),
]

# block bootstrap over trade dates
BLOCK_SESSIONS = 252                   # consecutive trade dates in one bootstrap block
DRAWS = 2000                           # bootstrap draws for every band
SEED = 20261209                        # seed of the draws, the same for every block

# behaviour
OUTPUT_DIR = REPO / "outputs"

if __name__ == "__main__":
    run(output_dir=OUTPUT_DIR, evaluation_name=EVALUATION_NAME, source_run=SOURCE_RUN, study_name=STUDY_NAME,
        power_runs=POWER_RUNS, sample=SAMPLE, cap=CAP, search_limit=SEARCH_LIMIT, search_step=SEARCH_STEP,
        sessions_per_year=SESSIONS_PER_YEAR, core_distances=CORE_DISTANCES, distance_buckets=DISTANCE_BUCKETS,
        vol_reference_distance=VOL_REFERENCE_DISTANCE, vol_groups=VOL_GROUPS, sharpe_limit=SHARPE_LIMIT,
        sharpe_step=SHARPE_STEP, blocks=BLOCKS, block_sessions=BLOCK_SESSIONS, draws=DRAWS, seed=SEED)
