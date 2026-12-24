"""The gap curve of positions u: the share at or below each x minus x, and the ranges a right density stays inside."""
import numpy as np
from scipy import stats


def _sorted_positions(u) -> np.ndarray:
    """u as floats in increasing order; raise when u is empty or a value is missing."""
    ordered = np.sort(np.asarray(u, dtype=float))
    if ordered.size == 0:
        raise ValueError("no positions u to place on the gap curve")
    if np.isnan(ordered).any():
        raise ValueError(f"{int(np.isnan(ordered).sum())} of {ordered.size} positions u are missing")
    return ordered


def shares_at_most(u, x) -> np.ndarray:
    """Share of u at or below each x."""
    ordered = _sorted_positions(u)
    return np.searchsorted(ordered, np.asarray(x, dtype=float), side="right") / ordered.size


def gaps(u, x) -> np.ndarray:
    """The gap curve at each x: share of u at or below x, minus x."""
    return shares_at_most(u, x) - np.asarray(x, dtype=float)


def largest_gap(u) -> float:
    """The largest |gap| anywhere from 0 to 1, exact from the sorted u."""
    ordered = _sorted_positions(u)
    position = np.arange(1, ordered.size + 1)
    # the curve jumps at each u: just after it the gap is i/n - u, just before it u - (i - 1)/n
    return float(max((position / ordered.size - ordered).max(), (ordered - (position - 1) / ordered.size).max()))


def point_half_widths(x, effective_rows: float, level: float) -> np.ndarray:
    """Half-width of the range a right density's gap stays inside at each x, at the confidence level."""
    x = np.asarray(x, dtype=float)
    return stats.norm.ppf(0.5 + level / 2) * np.sqrt(x * (1 - x) / effective_rows)


def curve_half_width(effective_rows: float, level: float) -> float:
    """Half-width of the Kolmogorov range for the largest gap of a right density anywhere on the curve."""
    return float(stats.kstwobign.ppf(level) / np.sqrt(effective_rows))
