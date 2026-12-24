"""Circular block bootstrap over trade dates: draws kept as counts per date, sums of a draw, bands and spreads."""
import math

import numpy as np


def _is_int(value) -> bool:
    """True for an int that is not a bool."""
    return isinstance(value, (int, np.integer)) and not isinstance(value, (bool, np.bool_))


def draw_counts(dates_count: int, block_sessions: int, draws: int, seed: int) -> np.ndarray:
    """How many times each date is taken in each draw, draws x dates_count; blocks wrap past the last date."""
    for label, value, lowest in (("dates_count", dates_count, 1), ("block_sessions", block_sessions, 1),
                                 ("draws", draws, 1), ("seed", seed, 0)):
        if not _is_int(value) or value < lowest:
            raise ValueError(f"{label} must be an int of at least {lowest}, got {value!r}")
    rng = np.random.default_rng(seed)
    starts = rng.integers(0, dates_count, size=(draws, math.ceil(dates_count / block_sessions)))
    # each start takes block_sessions consecutive positions; the blocks are joined in order and cut to dates_count
    positions = (starts[:, :, None] + np.arange(block_sessions)) % dates_count
    positions = positions.reshape(draws, -1)[:, :dates_count]
    flat = positions + dates_count * np.arange(draws)[:, None]
    return np.bincount(flat.ravel(), minlength=draws * dates_count).reshape(draws, dates_count)


def block_sums(counts, per_date) -> np.ndarray:
    """Sums of each draw, draws x columns, from counts (draws x dates) and per-date sums (dates x columns)."""
    counts, per_date = np.asarray(counts), np.asarray(per_date, dtype=float)
    if counts.ndim != 2:
        raise ValueError(f"counts must be draws x dates, got shape {counts.shape}")
    if per_date.ndim != 2 or per_date.shape[0] != counts.shape[1]:
        raise ValueError(f"per_date must hold one line for each of {counts.shape[1]} dates, got shape {per_date.shape}")
    return counts @ per_date


def interval(values, confidence_level: float) -> tuple:
    """(low, high): the percentile interval of the draws at the confidence level."""
    values = np.asarray(values, dtype=float)
    if values.ndim != 1 or values.size == 0:
        raise ValueError(f"values must be a non-empty list of draws, got shape {values.shape}")
    if not np.isfinite(values).all():
        raise ValueError(f"{int((~np.isfinite(values)).sum())} draws are not finite")
    if not 0 < confidence_level < 1:
        raise ValueError(f"confidence_level must lie between 0 and 1, got {confidence_level!r}")
    low, high = np.quantile(values, [(1 - confidence_level) / 2, (1 + confidence_level) / 2])
    return float(low), float(high)


def spread(values) -> float:
    """Standard deviation of the draws, ddof 1."""
    values = np.asarray(values, dtype=float)
    if values.ndim != 1 or values.size < 2:
        raise ValueError(f"values must be a list of at least 2 draws, got shape {values.shape}")
    return float(values.std(ddof=1))
