"""Grid search for the power tilt's risk aversion: the grid, each row's log score gain on it, and the best price."""
import math
import numbers

import numpy as np

# the search limit must be a whole number of steps within this relative tolerance
WHOLE_STEPS_TOLERANCE = 1e-9


def _is_finite_above_zero(value) -> bool:
    """True for a finite int or float above 0; bools are refused."""
    return isinstance(value, numbers.Real) and not isinstance(value, bool) and math.isfinite(value) and value > 0


def prices(search_limit, search_step) -> np.ndarray:
    """The search grid 0, step, ..., limit, built as whole numbers times the step."""
    if not (_is_finite_above_zero(search_limit) and _is_finite_above_zero(search_step)):
        raise ValueError(f"search_limit and search_step must be finite numbers above 0, "
                         f"got {search_limit!r} and {search_step!r}")
    steps = search_limit / search_step
    whole = round(steps)
    if abs(steps - whole) > WHOLE_STEPS_TOLERANCE * steps:
        raise ValueError(f"search_limit {search_limit} is not a whole number of steps of {search_step}")
    return np.arange(whole + 1) * search_step


def gains(log_normalisers, capped_outcome, prices) -> np.ndarray:
    """Log score gain of each row at each price, shape (rows, prices): price * min(k_T, c) - ln M."""
    log_normalisers = np.asarray(log_normalisers, dtype=float)
    capped_outcome = np.asarray(capped_outcome, dtype=float)
    prices = np.asarray(prices, dtype=float)
    if capped_outcome.ndim != 1 or prices.ndim != 1:
        raise ValueError("capped_outcome and prices must be 1-D arrays")
    if log_normalisers.shape != (len(capped_outcome), len(prices)):
        raise ValueError(f"log_normalisers must have shape ({len(capped_outcome)}, {len(prices)}), "
                         f"got {log_normalisers.shape}")
    return capped_outcome[:, None] * prices[None, :] - log_normalisers


def best(summed_gains, prices) -> tuple:
    """(price, summed gain, whether it is the last price) at the first largest summed gain."""
    summed_gains, prices = np.asarray(summed_gains, dtype=float), np.asarray(prices, dtype=float)
    if summed_gains.ndim != 1 or summed_gains.shape != prices.shape or len(prices) == 0:
        raise ValueError(f"summed_gains and prices must be 1-D of one length, got {summed_gains.shape} and "
                         f"{prices.shape}")
    if not np.isfinite(summed_gains).all():
        raise ValueError(f"summed gains are not finite at {int((~np.isfinite(summed_gains)).sum())} prices")
    position = int(np.argmax(summed_gains))
    return float(prices[position]), float(summed_gains[position]), position == len(prices) - 1
