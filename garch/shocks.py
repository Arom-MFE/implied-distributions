"""The shocks of a trade date: the standardized pool, its distribution function and its kernel density, or the normal."""
import math

import numpy as np
from scipy.special import ndtr

HISTORICAL = "historical"
NORMAL = "normal"
KINDS = (HISTORICAL, NORMAL)
# mean of e^2 below zero for a standard normal e
NORMAL_KAPPA = 0.5
# Silverman's rule: 0.9 * min(sd, IQR / 1.34) * n^(-1/5)
BANDWIDTH_FACTOR = 0.9
IQR_PER_SD = 1.34
BANDWIDTH_POWER = -0.2
# the grid reaches this many bandwidths past the pool's extremes, where the kernel sum is taken as zero
GRID_REACH_BANDWIDTHS = 6.0
# grid points per block of the exact kernel sum, so one block of grid by pool stays a few MB
GRID_POINTS_PER_BLOCK = 64
SQRT_TWO_PI = math.sqrt(2 * math.pi)


def raw_shocks(returns, mu: float, variances) -> np.ndarray:
    """(r_s - mu) / sigma_s for each return."""
    return (np.asarray(returns, dtype=float) - mu) / np.sqrt(variances)


def standardized(raw) -> np.ndarray:
    """Raw shocks less their mean, over their standard deviation with divisor n."""
    return (raw - raw.mean()) / raw.std()


def kappa(pool) -> float:
    """Mean of e^2 * 1{e < 0} over the pool."""
    return float(np.mean(pool ** 2 * (pool < 0)))


def bandwidth(pool) -> float:
    """Gaussian kernel bandwidth of the pool by Silverman's rule."""
    upper, lower = np.percentile(pool, [75, 25])
    return float(BANDWIDTH_FACTOR * min(pool.std(), (upper - lower) / IQR_PER_SD) * len(pool) ** BANDWIDTH_POWER)


def kernel_density(points, pool, bandwidth_value: float) -> np.ndarray:
    """Exact Gaussian kernel density of the pool at points: the full sum over the pool, in blocks of points."""
    points = np.atleast_1d(np.asarray(points, dtype=float))
    values = np.empty(len(points))
    for start in range(0, len(points), GRID_POINTS_PER_BLOCK):
        scaled = (points[start:start + GRID_POINTS_PER_BLOCK, None] - pool[None, :]) / bandwidth_value
        values[start:start + GRID_POINTS_PER_BLOCK] = np.exp(-0.5 * scaled ** 2).sum(axis=1)
    return values / (len(pool) * bandwidth_value * SQRT_TWO_PI)


def density_grid(pool, bandwidth_value: float, grid_step: float) -> tuple:
    """(grid, density on it): an even grid of step bandwidth * grid_step over the pool's range widened on each side."""
    step = bandwidth_value * grid_step
    low = pool.min() - GRID_REACH_BANDWIDTHS * bandwidth_value
    high = pool.max() + GRID_REACH_BANDWIDTHS * bandwidth_value
    grid = low + step * np.arange(int(np.ceil((high - low) / step)) + 1)
    return grid, kernel_density(grid, pool, bandwidth_value)


def distribution(kind: str, pool, grid_step: float) -> dict:
    """What chance_below and density_at need: the sorted pool and the density grid, or nothing for the normal."""
    if kind == NORMAL:
        return {"kind": NORMAL}
    if kind != HISTORICAL:
        raise ValueError(f"shocks must be one of {list(KINDS)}, got {kind!r}")
    bandwidth_value = bandwidth(pool)
    grid, values = density_grid(pool, bandwidth_value, grid_step)
    return {"kind": HISTORICAL, "pool": np.sort(pool), "bandwidth": bandwidth_value, "grid": grid, "values": values}


def chance_below(shocks: dict, y):
    """G(y): share of the pool at or below y, or the normal distribution function."""
    if shocks["kind"] == NORMAL:
        return ndtr(y)
    return np.searchsorted(shocks["pool"], y, side="right") / len(shocks["pool"])


def density_at(shocks: dict, y):
    """g(y): the kernel density read from its grid by linear interpolation, zero outside, or the normal density."""
    if shocks["kind"] == NORMAL:
        return np.exp(-0.5 * np.square(y)) / SQRT_TWO_PI
    return np.interp(y, shocks["grid"], shocks["values"], left=0.0, right=0.0)
