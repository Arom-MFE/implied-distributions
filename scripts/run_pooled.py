"""Pool the log score gain of every density over the raw density and over each benchmark across distances, with bands
from a block bootstrap over trade dates and the share of rows where it wins, and find the weight of the best mix of
each option-implied density with each benchmark.

Set what you want below and run this file. It reads the stored rows of the raw source, of each correction in
CORRECTIONS and of each benchmark in BENCHMARKS, and the confidence level of the raw source's results for each block
from scripts/run_evaluation.py. It writes pooled_gain.csv, mix_weight.csv and _spec.json of each block under
outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<STUDY_NAME>/results/<start>_<end>/ again on every run. A block
stored with other settings stops the run before anything is computed.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from study.run_pooled import run  # noqa: E402

# what to pool
EVALUATION_NAME = "pm_thetadata_yahoo"
SOURCE_RUN = "svi_v2"                  # density run whose fitted rows are the raw density
STUDY_NAME = "pooled_v1"               # saved with each block's results; changing a setting means a new name
CORRECTIONS = ["beta_v1", "calendar_v1", "power_v1", "sharpe_v1", "power_g1", "power_g2", "power_g4"]
BENCHMARKS = ["gjr_fhs_v1"]            # history-only densities each option-implied density is compared and mixed with
SAMPLE = "strict"                      # "strict" or "extended", the rows pooled

# distances in sessions to expiry, each bucket from low to high; all distances also pool as one group
DISTANCE_BUCKETS = [(1, 5), (6, 21), (22, 63), (64, 126)]

# blocks of trade dates; each must already be scored for the raw source by scripts/run_evaluation.py
BLOCKS = [
    ("2012-06-01", "2026-11-27"),
    ("2017-05-01", "2026-11-27"),
]

# block bootstrap over trade dates
BLOCK_SESSIONS = 252                   # consecutive trade dates in one bootstrap block
DRAWS = 2000                           # bootstrap draws for every band
SEED = 20261209                        # seed of the draws, the same for every block

# mix weights searched from 0 to 1
MIX_STEP = 0.01                        # grid step; 1 must be a whole number of steps

# behaviour
OUTPUT_DIR = REPO / "outputs"

if __name__ == "__main__":
    run(output_dir=OUTPUT_DIR, evaluation_name=EVALUATION_NAME, source_run=SOURCE_RUN, study_name=STUDY_NAME,
        corrections=CORRECTIONS, benchmarks=BENCHMARKS, sample=SAMPLE, distance_buckets=DISTANCE_BUCKETS,
        blocks=BLOCKS, block_sessions=BLOCK_SESSIONS, draws=DRAWS, seed=SEED, mix_step=MIX_STEP)
