"""The capped power tilt p(K) = q(K) exp(g min(k, cap)) / M of a risk-neutral density, k = ln(K / forward).

Exact masses of the raw distribution on a grid in at-the-money standard deviations, each weighted at its middle.
"""
import math
import numbers

import numpy as np

from evaluation import positions
from rnd import density as raw_density
from rnd import store as rnd_store

# Grid reaches and steps in at-the-money standard deviations; changing any constant here means new run names.
CORE_REACH = 12.0
CORE_STEP = 0.01
OUTER_GROWTH = 1.03
OUTER_REACH = 200.0
CHUNK_ROWS = 2000
PARAM_NAMES = ("price_of_risk", "log_cap", "log_normaliser")

LAST_QUOTE = "last_quote"
CHANCE_TOLERANCE = 1e-12
LOG_NORMALISER_TOLERANCE = 1e-10
PRICE_STEP_TOLERANCE = 1e-9


def edges() -> np.ndarray:
    """The grid x in at-the-money standard deviations, rising: an even core, then steps growing out to OUTER_REACH."""
    core_steps = round(CORE_REACH / CORE_STEP)
    if not math.isclose(core_steps * CORE_STEP, CORE_REACH, rel_tol=1e-12):
        raise ValueError(f"CORE_REACH {CORE_REACH} is not a whole number of CORE_STEP {CORE_STEP}")
    core = np.arange(-core_steps, core_steps + 1) * CORE_STEP
    outer, position, step = [], CORE_REACH, CORE_STEP
    while position + step < OUTER_REACH:
        position += step
        outer.append(position)
        step *= OUTER_GROWTH
    outer = np.array([*outer, OUTER_REACH])
    return np.concatenate([-outer[::-1], core, outer])


def raw_cells(forward, sd, smile, params) -> dict:
    """Raw distribution on each row's grid and its exact cell masses; rows share smile, params (parameters, rows).

    Returns x (edges,); k_edge and distribution (rows, edges); mass and k (rows, edges + 1), tails first and last;
    largest_fall (rows,).
    """
    x = edges()
    forward, sd = np.asarray(forward, dtype=float), np.asarray(sd, dtype=float)
    k_edge = sd[:, None] * x
    strike = forward[:, None] * np.exp(k_edge)
    params = np.asarray(params, dtype=float)[:, :, None]
    clipped = np.clip(raw_density.cdf(strike, forward[:, None], smile, params), 0, 1)
    # a fitted smile can let the distribution fall a little; the running maximum keeps every cell mass >= 0
    distribution = np.maximum.accumulate(clipped, axis=1)
    mass = np.concatenate([distribution[:, :1], np.diff(distribution, axis=1), 1 - distribution[:, -1:]], axis=1)
    k = np.concatenate([k_edge[:, :1], (k_edge[:, :-1] + k_edge[:, 1:]) / 2, k_edge[:, -1:]], axis=1)
    return {
        "x": x, "k_edge": k_edge, "distribution": distribution, "mass": mass, "k": k,
        "largest_fall": (distribution - clipped).max(axis=1),
    }


def log_cap(cap, cells, k_max) -> np.ndarray:
    """Log cap of each row: k_max for "last_quote", or k_edge where the raw distribution first reaches a level."""
    if isinstance(cap, str):
        if cap != LAST_QUOTE:
            raise ValueError(f"cap must be {LAST_QUOTE!r} or a level strictly between 0 and 1, got {cap!r}")
        caps = np.array(k_max, dtype=float)
    elif isinstance(cap, numbers.Real) and not isinstance(cap, bool) and 0 < cap < 1:
        reached = cells["distribution"] >= cap
        first = reached.argmax(axis=1)
        caps = np.take_along_axis(cells["k_edge"], first[:, None], axis=1)[:, 0]
        caps[~reached.any(axis=1)] = np.nan
    else:
        raise ValueError(f"cap must be {LAST_QUOTE!r} or a level strictly between 0 and 1, got {cap!r}")
    caps[~(caps > 0)] = np.nan
    return caps


def _check_prices(prices) -> None:
    """Raise unless prices is a non-empty 1-D array of finite values >= 0 rising in equal steps."""
    if prices.ndim != 1 or len(prices) == 0 or not np.isfinite(prices).all() or (prices < 0).any():
        raise ValueError("prices must be a non-empty 1-D array of finite values >= 0")
    steps = np.diff(prices)
    if len(steps) and ((steps <= 0).any() or np.abs(steps - steps[0]).max() > PRICE_STEP_TOLERANCE * steps[0]):
        raise ValueError("prices must rise in equal steps")


def log_normalisers(cells, log_cap, prices) -> np.ndarray:
    """ln M of each row at each price, shape (rows, prices); prices rise in equal steps from a value >= 0."""
    prices = np.asarray(prices, dtype=float)
    _check_prices(prices)
    capped = np.minimum(cells["k"], np.asarray(log_cap, dtype=float)[:, None])
    weights = cells["mass"] * np.exp(prices[0] * capped)
    result = np.empty((len(capped), len(prices)))
    result[:, 0] = np.log(weights.sum(axis=1))
    if len(prices) > 1:
        factor = np.exp((prices[1] - prices[0]) * capped)
        for column in range(1, len(prices)):
            weights *= factor
            result[:, column] = np.log(weights.sum(axis=1))
    return result


def _chance_below(cells, cumulative, total, rows, log_cap, price_of_risk, forward, sd, smile, params, strike):
    """Tilted chance below strike on the given rows: whole cells before the strike's cell plus part of its own."""
    log_return = np.log(strike / forward)
    x_strike = log_return / sd
    x = cells["x"]
    inside = (x_strike >= x[0]) & (x_strike < x[-1])
    if not inside.all():
        raise ValueError(f"{int((~inside).sum())} strike(s) lie outside the grid of {OUTER_REACH} standard deviations")
    cell = np.searchsorted(x, x_strike, side="right") - 1
    part = raw_density.cdf(strike, forward, smile, params) - cells["distribution"][rows, cell]
    part = np.clip(part, 0, cells["mass"][rows, cell + 1])
    k_star = (cells["k_edge"][rows, cell] + log_return) / 2
    return (cumulative[rows, cell] + part * np.exp(price_of_risk * np.minimum(k_star, log_cap))) / total


def tilted(cells, log_cap, price_of_risk, forward, sd, smile, params, strikes) -> dict:
    """ln M, chances below strikes (rows, targets; missing stays missing) and the log return's mean and variance."""
    log_cap, price_of_risk, forward, sd = (
        np.asarray(values, dtype=float) for values in (log_cap, price_of_risk, forward, sd)
    )
    params, strikes = np.asarray(params, dtype=float), np.asarray(strikes, dtype=float)
    k = cells["k"]
    weights = cells["mass"] * np.exp(price_of_risk[:, None] * np.minimum(k, log_cap[:, None]))
    total = weights.sum(axis=1)
    log_normaliser = np.log(total)
    if not np.isfinite(log_normaliser).all():
        bad = int((~np.isfinite(log_normaliser)).sum())
        raise ValueError(f"log normaliser is not finite on {bad} of {len(k)} rows")
    mean = (weights * k).sum(axis=1) / total
    variance = (weights * (k - mean[:, None]) ** 2).sum(axis=1) / total
    # cumulative[:, i]: weight of the left tail and of every cell before cell i
    cumulative = np.cumsum(weights, axis=1)
    chances = np.full(strikes.shape, np.nan)
    for target in range(strikes.shape[1]):
        rows = np.flatnonzero(~np.isnan(strikes[:, target]))
        chances[rows, target] = _chance_below(
            cells, cumulative, total[rows], rows, log_cap[rows], price_of_risk[rows], forward[rows], sd[rows], smile,
            params[:, rows], strikes[rows, target],
        )
    bad = (chances < -CHANCE_TOLERANCE) | (chances > 1 + CHANCE_TOLERANCE)
    if bad.any():
        raise ValueError(f"{int(bad.sum())} chance(s) lie outside [0, 1] by more than {CHANCE_TOLERANCE}")
    return {
        "log_normaliser": log_normaliser, "chances": chances, "mean_log_return": mean, "variance_log_return": variance,
    }


def log_gain(log_return, log_cap, price_of_risk, log_normaliser):
    """ln(tilted density / raw density) at log_return = ln(K / forward), element by element."""
    return price_of_risk * np.minimum(log_return, log_cap) - log_normaliser


def _tilt_params(params) -> tuple:
    """(price_of_risk, log_cap, log_normaliser) as floats from params in PARAM_NAMES order."""
    values = np.asarray(params, dtype=float)
    if values.shape != (len(PARAM_NAMES),):
        raise ValueError(f"params must hold {PARAM_NAMES} in that order, got shape {values.shape}")
    return tuple(float(value) for value in values)


def _strike_values(strikes) -> np.ndarray:
    """strikes as a float array; raise unless it is a number or 1-D."""
    values = np.asarray(strikes, dtype=float)
    if values.ndim > 1:
        raise ValueError(f"strikes must be a number or a 1-D array, got shape {values.shape}")
    return values


def distribution(slice_row, params, strikes):
    """Tilted chance of ending at or below strikes for one slices row; params in PARAM_NAMES order."""
    price_of_risk, cap, log_normaliser = _tilt_params(params)
    strikes = _strike_values(strikes)
    smile, smile_params = rnd_store.curve_from_row(slice_row)
    smile_params = smile_params[:, None]
    forward = np.array([float(slice_row["forward"])])
    sd = np.sqrt(positions.atm_total_variance(smile, smile_params))
    cells = raw_cells(forward, sd, smile, smile_params)
    result = tilted(cells, [cap], [price_of_risk], forward, sd, smile, smile_params, strikes.reshape(1, -1))
    rebuilt = result["log_normaliser"][0]
    if not abs(rebuilt - log_normaliser) <= LOG_NORMALISER_TOLERANCE:
        raise ValueError(f"rebuilt log normaliser {rebuilt!r} differs from the stored {log_normaliser!r} "
                         f"by more than {LOG_NORMALISER_TOLERANCE}")
    return result["chances"][0].reshape(strikes.shape)[()]


def log_density_gain(slice_row, params, strikes):
    """ln(tilted density / raw density) at strikes for one slices row; params in PARAM_NAMES order."""
    price_of_risk, cap, log_normaliser = _tilt_params(params)
    log_return = np.log(_strike_values(strikes) / float(slice_row["forward"]))
    return log_gain(log_return, cap, price_of_risk, log_normaliser)


def density(slice_row, params, strikes):
    """Tilted density per index point at strikes for one slices row: the raw density times exp(log gain)."""
    return rnd_store.density_from_row(slice_row, _strike_values(strikes)) * np.exp(
        log_density_gain(slice_row, params, strikes)
    )
