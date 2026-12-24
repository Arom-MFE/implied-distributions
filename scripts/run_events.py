"""Price the chance of ending at or below five levels around the forward under every density and score it against what
happened, distance by distance.

Set what you want below and run this file. It first computes the chances of each benchmark in BENCHMARKS for every
trade date from HISTORY_START to HISTORY_END that holds raw rows, from the benchmark's stored model with the paths that
made its stored rows, checks each date against the stored daily state and rows, and stores them under
outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<STUDY_NAME>/options/<roots>/<SOURCE_RUN>_<benchmark>/; dates already
stored are skipped unless OVERWRITE. It then scores the raw density, each correction in CORRECTIONS and each benchmark
over each block and writes events.csv and _spec.json of the block under
outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<STUDY_NAME>/results/<start>_<end>/ again on every run. Stored
settings that differ stop the run before anything is computed.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from study.run_events import run  # noqa: E402

# what to score
EVALUATION_NAME = "pm_thetadata_yahoo"
SOURCE_RUN = "svi_v2"                  # density run whose fitted rows are the raw density
HISTORY_START = "2012-06-01"           # first trade date of the benchmark's chances
HISTORY_END = "2026-11-27"             # last trade date of the benchmark's chances
STUDY_NAME = "events_v1"               # saved with the chances and each block's results; new settings need a new name
LEVELS = [-2, -1, 0, 1, 2]             # levels in at-the-money sd of the log return around the forward, rising
CORRECTIONS = ["beta_v1", "calendar_v1", "power_v1", "sharpe_v1", "power_g1", "power_g2", "power_g4"]
BENCHMARKS = ["gjr_fhs_v1"]            # history-only densities whose chances are computed from their stored model

# blocks of trade dates; each must already be scored for the raw source by scripts/run_evaluation.py
BLOCKS = [
    ("2012-06-01", "2026-11-27"),
    ("2017-05-01", "2026-11-27"),
]

# behaviour
WORKERS = 4                            # processes computing the benchmark's trade dates
OVERWRITE = False                      # True computes and replaces stored chances again
DATA_DIR = REPO / "data"
OUTPUT_DIR = REPO / "outputs"

if __name__ == "__main__":
    run(data_dir=DATA_DIR, output_dir=OUTPUT_DIR, evaluation_name=EVALUATION_NAME, source_run=SOURCE_RUN,
        history_start=HISTORY_START, history_end=HISTORY_END, study_name=STUDY_NAME, levels=LEVELS,
        corrections=CORRECTIONS, benchmarks=BENCHMARKS, blocks=BLOCKS, workers=WORKERS, overwrite=OVERWRITE)
