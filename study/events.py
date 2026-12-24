"""What happened at the level strikes, and how the chances priced below each level score against it, by distance."""
import numpy as np
import pandas as pd
from scipy import stats

from evaluation import windows
from evaluation.measures import MIN_GROUP_ROWS, SAMPLES
from study.chances import chance_column, level_strikes

SCORE_COLUMNS = [
    "density", "sample", "distance", "level", "rows", "overlap", "effective_rows", "priced", "happened", "gap",
    "band_low", "band_high", "brier", "brier_gain", "brier_gain_low", "brier_gain_high",
]


def outcomes(rows, strikes) -> pd.DataFrame:
    """1.0 where close is at or below the strike, 0.0 above it, missing where close or the strike is missing."""
    if not strikes.index.equals(rows.index):
        raise ValueError("strikes must be a frame on the rows' index")
    close = rows["close"].to_numpy(dtype=float)[:, None]
    values = strikes.to_numpy(dtype=float)
    below = (close <= values).astype(float)
    below[np.isnan(close) | np.isnan(values)] = np.nan
    return pd.DataFrame(below, index=rows.index, columns=strikes.columns)


def mean_band(values, session_index, distance: int, confidence_level: float) -> dict:
    """Mean with a t band widened for overlapping outcome windows, the band evaluation.measures gives a mean."""
    order = np.argsort(np.asarray(session_index), kind="stable")
    values = np.asarray(values, dtype=float)[order]
    numbers = windows.overlap_numbers(np.asarray(session_index)[order], distance)
    rows, overlap, effective_rows = numbers["rows"], numbers["overlap"], numbers["effective_rows"]
    estimate = values.mean()
    spread = float(((values - estimate) ** 2).sum()) / (rows - overlap)
    tail = (1 - confidence_level) / 2
    half = stats.t.ppf(1 - tail, effective_rows - 1) * np.sqrt(spread * overlap / rows)
    return {"estimate": estimate, "low": estimate - half, "high": estimate + half, "rows": rows, "overlap": overlap,
            "effective_rows": effective_rows}


def _scored_rows(name: str, sample: str, rows, chances, raw_chances, happened) -> np.ndarray:
    """True on the sample's rows with every chance and a close; raise if a raw chance is missing on one of them."""
    chosen = rows[SAMPLES[sample]].to_numpy(dtype=bool)
    scored = chosen & np.isfinite(chances).all(axis=1) & np.isfinite(happened).all(axis=1)
    left_out = chosen & ~scored
    if left_out.any():
        print(f"score {name}, sample {sample}: {int(left_out.sum())} sample rows left out: a chance or close missing")
    no_raw = scored & ~np.isfinite(raw_chances).all(axis=1)
    if no_raw.any():
        raise ValueError(f"score {name}, sample {sample}: {int(no_raw.sum())} scored rows have no raw chance")
    return scored


def _level_line(chance, raw_chance, happened, session_index, distance: int, confidence_level: float) -> dict:
    """Priced, happened, the gap with its band, the Brier score and its gain over raw with its band, for one level."""
    gap = mean_band(happened - chance, session_index, distance, confidence_level)
    # Brier gain = raw squared error minus the density's squared error, so above 0 means closer than raw
    gain = mean_band((raw_chance - happened) ** 2 - (chance - happened) ** 2, session_index, distance,
                     confidence_level)
    return {
        "rows": gap["rows"], "overlap": gap["overlap"], "effective_rows": gap["effective_rows"],
        "priced": chance.mean(), "happened": happened.mean(), "gap": gap["estimate"], "band_low": gap["low"],
        "band_high": gap["high"], "brier": ((chance - happened) ** 2).mean(), "brier_gain": gain["estimate"],
        "brier_gain_low": gain["low"], "brier_gain_high": gain["high"],
    }


def score(name: str, rows, chances, raw_chances, levels, confidence_level: float) -> pd.DataFrame:
    """SCORE_COLUMNS for each sample, distance with at least MIN_GROUP_ROWS scored rows, and level.

    rows are the density's own rows of one block, with its own sample flags; chances and raw_chances on their index.
    """
    for label, frame in (("chances", chances), ("raw_chances", raw_chances)):
        if not frame.index.equals(rows.index):
            raise ValueError(f"{label} must be on the rows' index")
    columns = [chance_column(level) for level in levels]
    chance_values = chances[columns].to_numpy(dtype=float)
    raw_values = raw_chances[columns].to_numpy(dtype=float)
    happened = outcomes(rows, level_strikes(rows, levels)).to_numpy(dtype=float)
    distances = rows["sessions_to_expiry"].to_numpy()
    session_index = rows["asof_session_index"].to_numpy()
    lines = []
    for sample in SAMPLES:
        scored = _scored_rows(name, sample, rows, chance_values, raw_values, happened)
        for distance in np.unique(distances[scored]):
            at = np.flatnonzero(scored & (distances == distance))
            if at.size < MIN_GROUP_ROWS:
                continue
            for column, level in enumerate(levels):
                line = _level_line(chance_values[at, column], raw_values[at, column], happened[at, column],
                                   session_index[at], int(distance), confidence_level)
                lines.append({"density": name, "sample": sample, "distance": int(distance), "level": int(level),
                              **line})
    return pd.DataFrame(lines, columns=SCORE_COLUMNS)
