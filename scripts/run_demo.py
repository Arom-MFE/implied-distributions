"""Run the whole pipeline on a made-up market with a known density: the quick start for someone with no data.

Set what you want below and run this file. It writes its quotes and closes as ordinary files, brings them in through the
import, fits the densities, compares them with the true ones and scores them. Whatever is stored already is skipped.
"""
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from demo.run import run  # noqa: E402

# the made-up market
START = "2024-01-02"             # first trade date
END = "2024-12-31"               # last trade date
SEED = 1                         # of the index path and of the quote noise
FIRST_CLOSE = 1000.0             # index close on the session before START
EXPIRY_DISTANCES = [1, 5, 10, 21, 42, 63, 126]   # sessions to expiry listed on every trade date
CALM_SHARE = 0.95                # share of calm days; the other days are rough
CALM_VOL = 0.007                 # standard deviation of a calm day's log return
ROUGH_VOL = 0.025                # of a rough day's
ROUGH_MEAN = -0.01               # mean log return of a rough day; the calm mean makes the index a martingale
STRIKE_STEP = 2.5                # index points
STRIKE_RANGE = (0.5, 1.5)        # lowest and highest strike over the close
TICK = 0.05                      # bids and asks are whole ticks
HALF_SPREAD = 0.01               # half the bid-ask spread over the true price; at least one tick
MID_NOISE = 0.5                  # the mid is off the true price by up to this share of the half spread

# density settings, as in scripts/run_rnd.py
MIN_BID = 0.05                   # index points
MAX_QUOTE_AGE_SECONDS = 300
FORWARD_PAIRS = 10               # put-call pairs nearest the money that set the forward
MIN_POINTS_PER_SIDE = 5
SMILE = "svi"
FIT_OBJECTIVE = "vol"            # "price" exists but does not converge on many expiries yet
BUTTERFLY_PENALTY = 1e6

# sample rules, as in scripts/run_evaluation.py
MAX_PARITY_RMSE_OVER_FORWARD = 0.0025    # share of the forward
MAX_RMS_VOL_ERROR_PCT = 3                # vol points
MAX_ABS_VARIANCE_GAP_PCT = 15            # percent
MIN_DISCOUNT = 0.9
MIN_SHARE_OK_PER_SESSION = 0.70
EXCLUDED_SESSIONS = []                   # trade dates left out by hand
MAX_CALENDAR_DAYS = 365
POSITION_CLIP = 1e-6

# measures, as in scripts/run_evaluation.py
HEADLINE_DISTANCES = [1, 5, 10, 21, 42, 63, 126]    # trading days
TAIL_SIZES = [0.05, 0.10]
CONFIDENCE_LEVEL = 0.95
CLOSED_DAYS_SPLIT_UP_TO = 4            # largest distance split by closed days
MIN_EXPECTED_PER_BUCKET = 30
MAX_BUCKETS = 20
CHART_BUCKETS = 10
RELIABLE_CALENDAR_DAYS = 180           # marked in the figures only

# behaviour
FIGURES = False                  # the pipeline's own pictures of every expiry and block; slow
DATA_DIR = REPO / "data"
OUTPUT_DIR = REPO / "outputs"

if __name__ == "__main__":
    run(data_dir=DATA_DIR, output_dir=OUTPUT_DIR,
        market_settings={
            "start": START, "end": END, "seed": SEED, "first_close": FIRST_CLOSE, "expiry_distances": EXPIRY_DISTANCES,
            "calm_share": CALM_SHARE, "calm_vol": CALM_VOL, "rough_vol": ROUGH_VOL, "rough_mean": ROUGH_MEAN,
            "strike_step": STRIKE_STEP, "strike_range": STRIKE_RANGE, "tick": TICK, "half_spread": HALF_SPREAD,
            "mid_noise": MID_NOISE,
        },
        settings={
            "min_bid": MIN_BID, "max_quote_age_seconds": MAX_QUOTE_AGE_SECONDS, "forward_pairs": FORWARD_PAIRS,
            "min_points_per_side": MIN_POINTS_PER_SIDE, "smile": SMILE, "fit_objective": FIT_OBJECTIVE,
            "butterfly_penalty": BUTTERFLY_PENALTY,
        },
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
