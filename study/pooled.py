"""Pooled log score gain of one density over another across distances, its win rate, and the best mix weight of an
option-implied density with a benchmark, each with block bootstrap bands over trade dates."""
import numpy as np
import pandas as pd

from study import bootstrap, sources

# how far the grid's last weight may miss 1, relative
WHOLE_STEPS_TOLERANCE = 1e-9
GAIN_COLUMNS = ["this", "other", "distance_low", "distance_high", "rows", "trade_dates", "estimate", "spread",
                "band_low", "band_high", "win_rate", "win_low", "win_high"]
MIX_COLUMNS = ["density", "benchmark", "distance_low", "distance_high", "rows", "weight", "weight_low", "weight_high",
               "mix_gain"]


def mix_weights(step) -> np.ndarray:
    """Weights 0, step, ..., 1 as whole numbers times step; 1 must be a whole number of steps."""
    if isinstance(step, (bool, np.bool_)) or not isinstance(step, (int, float, np.number)) or not 0 < step <= 1:
        raise ValueError(f"mix_step must be a number above 0 and at most 1, got {step!r}")
    steps = round(1 / step)
    if abs(steps * step - 1) > WHOLE_STEPS_TOLERANCE:
        raise ValueError(f"mix_step {step!r} does not divide 1 into a whole number of steps")
    return np.arange(steps + 1) * step


def groups(distance_buckets: list) -> list:
    """(low, high) of each bucket, then of all distances from the lowest low to the highest high."""
    lows, highs = zip(*distance_buckets)
    return [(int(low), int(high)) for low, high in distance_buckets] + [(int(min(lows)), int(max(highs)))]


def gain_pairs(raw_name: str, corrections: list, benchmarks: list) -> list:
    """(this, other): each correction and benchmark against raw, then raw and each correction against each benchmark."""
    against_raw = [(name, raw_name) for name in [*corrections, *benchmarks]]
    against_benchmark = [(name, benchmark) for name in [raw_name, *corrections] for benchmark in benchmarks]
    return against_raw + against_benchmark


def pair_rows(tables: dict, this: str, other: str, flag: str, low: int, high: int) -> tuple:
    """(asof dates, d): rows in the sample of both tables with a log_density in both, distances low to high;
    d = this log_density minus the other's."""
    this_rows, other_rows = tables[this], tables[other]
    this_density = this_rows[sources.LOG_DENSITY].to_numpy(dtype=float)
    other_density = other_rows[sources.LOG_DENSITY].to_numpy(dtype=float)
    distance = this_rows[sources.DISTANCE].to_numpy()
    chosen = (this_rows[flag].to_numpy(dtype=bool) & other_rows[flag].to_numpy(dtype=bool)
              & ~np.isnan(this_density) & ~np.isnan(other_density) & (distance >= low) & (distance <= high))
    return this_rows["asof_date"].to_numpy()[chosen], this_density[chosen] - other_density[chosen]


def mix_values(d, weights) -> np.ndarray:
    """ln(w p_A + (1 - w) p_B) - ln p_B = log1p(w expm1(d)) for every row and weight, rows x weights."""
    values = np.log1p(np.outer(np.expm1(d), weights))
    if not np.isfinite(values).all():
        raise ValueError(f"{int((~np.isfinite(values)).sum())} mix values are not finite")
    return values


def _check_rows(d, draw_rows) -> None:
    """Raise when a group holds no row or a draw takes none of its rows, since its ratios are then undefined."""
    if len(d) == 0:
        raise ValueError("the group holds no row")
    if (draw_rows == 0).any():
        raise ValueError(f"{int((draw_rows == 0).sum())} draws take no row of the group")


def gain_line(d, asof_dates, dates: list, counts, confidence_level: float) -> dict:
    """Mean of d, its spread and band over the draws, and the share of rows with d > 0 with its band."""
    per_date = sources.per_date(np.column_stack([d, np.ones(len(d)), d > 0]), asof_dates, dates)
    total, row_total, win_total = per_date.sum(axis=0)
    draw_sum, draw_rows, draw_wins = bootstrap.block_sums(counts, per_date).T
    _check_rows(d, draw_rows)
    draw_estimates, draw_win_rates = draw_sum / draw_rows, draw_wins / draw_rows
    band_low, band_high = bootstrap.interval(draw_estimates, confidence_level)
    win_low, win_high = bootstrap.interval(draw_win_rates, confidence_level)
    return {
        "rows": len(d), "trade_dates": int((per_date[:, 1] > 0).sum()), "estimate": total / row_total,
        "spread": bootstrap.spread(draw_estimates), "band_low": band_low, "band_high": band_high,
        "win_rate": win_total / row_total, "win_low": win_low, "win_high": win_high,
    }


def mix_line(d, asof_dates, dates: list, counts, weights, confidence_level: float) -> dict:
    """The first weight of the density with the largest summed mix value, its band over the draws, and the gain of
    that mix over the density alone, per row."""
    per_date = sources.per_date(mix_values(d, weights), asof_dates, dates)
    totals = per_date.sum(axis=0)
    best = int(totals.argmax())
    draw_rows = bootstrap.block_sums(counts, sources.per_date(np.ones((len(d), 1)), asof_dates, dates))[:, 0]
    _check_rows(d, draw_rows)
    draw_weights = weights[bootstrap.block_sums(counts, per_date).argmax(axis=1)]
    weight_low, weight_high = bootstrap.interval(draw_weights, confidence_level)
    return {"rows": len(d), "weight": float(weights[best]), "weight_low": weight_low, "weight_high": weight_high,
            "mix_gain": (totals[best] - totals[-1]) / len(d)}


def gain_table(tables: dict, pairs: list, distance_groups: list, flag: str, dates: list, counts,
               confidence_level: float) -> pd.DataFrame:
    """One gain line for every pair and distance group."""
    lines = []
    for this, other in pairs:
        for low, high in distance_groups:
            asof_dates, d = pair_rows(tables, this, other, flag, low, high)
            lines.append({"this": this, "other": other, "distance_low": low, "distance_high": high,
                          **gain_line(d, asof_dates, dates, counts, confidence_level)})
    return pd.DataFrame(lines, columns=GAIN_COLUMNS)


def mix_table(tables: dict, mixes: list, distance_groups: list, flag: str, dates: list, counts, weights,
              confidence_level: float) -> pd.DataFrame:
    """One mix line for every (density, benchmark) and distance group."""
    lines = []
    for density, benchmark in mixes:
        for low, high in distance_groups:
            asof_dates, d = pair_rows(tables, density, benchmark, flag, low, high)
            lines.append({"density": density, "benchmark": benchmark, "distance_low": low, "distance_high": high,
                          **mix_line(d, asof_dates, dates, counts, weights, confidence_level)})
    return pd.DataFrame(lines, columns=MIX_COLUMNS)
