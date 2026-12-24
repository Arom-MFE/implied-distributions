"""The price of risk the closes ask for, by group of rows: risk aversion, Sharpe ratio, premium, variance ratio and the
gain at every price. Each is a ratio or an argmax of per-date sums, so every bootstrap draw gives it again from
counts @ per-date sums."""
import numpy as np
import pandas as pd

from correction import store, tilts
from correction.power import fit
from study import bootstrap, sources

DISTANCE = sources.DISTANCE
VOLATILITY_COLUMN = "atm_vol_pct"
ALL = "all"
DISTANCE_KIND = "distance"
BUCKET = "bucket"
VOLATILITY = "volatility"
POWER = store.POWER_METHOD
SHARPE = store.SHARPE_METHOD


def distance_groups(rows, core_distances: list, distance_buckets: list) -> list:
    """(group_kind, group, mask) of all distances from the lowest bucket low to the highest, each core distance, each
    bucket."""
    distance = rows[DISTANCE].to_numpy()
    first, last = distance_buckets[0][0], distance_buckets[-1][1]
    groups = [(ALL, ALL, (distance >= first) & (distance <= last))]
    groups += [(DISTANCE_KIND, str(day), distance == day) for day in core_distances]
    groups += [(BUCKET, f"{low}-{high}", (distance >= low) & (distance <= high)) for low, high in distance_buckets]
    return groups


def _check_nearest_ties(nearest, chosen) -> None:
    """Raise when a date holds two rows at its chosen distance whose volatilities differ."""
    tied = nearest.merge(chosen[["asof_date", DISTANCE]], on=["asof_date", DISTANCE])
    differ = tied.groupby("asof_date")[VOLATILITY_COLUMN].nunique() > 1
    if differ.any():
        raise ValueError(f"{int(differ.sum())} dates hold two rows at their nearest distance with different "
                         f"{VOLATILITY_COLUMN}, such as {differ[differ].index[0]}")


def date_volatility_groups(rows, reference_distance: int, vol_groups: int) -> pd.Series:
    """Group of each trade date holding rows, 1 (lowest) to vol_groups, by the atm_vol_pct of its row nearest
    reference_distance (the shorter on a tie); indexed by asof_date."""
    gap = (rows[DISTANCE] - reference_distance).abs()
    nearest = rows.assign(gap=gap).sort_values(["asof_date", "gap", DISTANCE], kind="stable")
    chosen = nearest.drop_duplicates("asof_date")
    _check_nearest_ties(nearest, chosen)
    volatility = chosen[VOLATILITY_COLUMN].to_numpy(dtype=float)
    if not np.isfinite(volatility).all():
        raise ValueError(f"{int((~np.isfinite(volatility)).sum())} dates have no finite {VOLATILITY_COLUMN} at their "
                         f"row nearest {reference_distance} sessions")
    if len(chosen) < vol_groups:
        raise ValueError(f"{len(chosen)} trade dates cannot fill {vol_groups} volatility groups")
    # rank by volatility, ties by date, then cut the ranks into vol_groups groups of equal size
    ranked = chosen.sort_values([VOLATILITY_COLUMN, "asof_date"], kind="stable")
    group = np.arange(len(ranked)) * vol_groups // len(ranked) + 1
    return pd.Series(group, index=ranked["asof_date"].to_numpy(), name="volatility_group").sort_index()


def volatility_groups(rows, reference_distance: int, vol_groups: int) -> list:
    """(group_kind, group, mask) of each volatility group; every row takes its date's group."""
    by_date = date_volatility_groups(rows, reference_distance, vol_groups)
    row_group = rows["asof_date"].map(by_date).to_numpy()
    return [(VOLATILITY, f"{group} of {vol_groups}", row_group == group) for group in range(1, vol_groups + 1)]


def groups(rows, core_distances: list, distance_buckets: list, reference_distance: int, vol_groups: int) -> list:
    """Every group of the study in table order; raise naming any group without rows."""
    found = (distance_groups(rows, core_distances, distance_buckets)
             + volatility_groups(rows, reference_distance, vol_groups))
    empty = [f"{kind} {text}" for kind, text, mask in found if not mask.any()]
    if empty:
        raise ValueError(f"groups without rows: {', '.join(empty)}")
    return found


def group_sums(values, rows, mask, dates) -> np.ndarray:
    """Per-date sums, dates x columns, of values (rows x columns) over the rows in mask."""
    values = np.asarray(values, dtype=float)
    return sources.per_date(values[mask], rows["asof_date"].to_numpy()[mask], dates)


def _check_finite(draws, label: str) -> None:
    """Raise naming label when a draw is not finite, as when a draw holds no row of the group."""
    bad = ~np.isfinite(draws)
    if bad.any():
        raise ValueError(f"{label}: {int(bad.sum())} draws are not finite")


def _band(draws, level: float, label: str) -> tuple:
    """(spread, low, high) of the draws."""
    _check_finite(draws, label)
    return (bootstrap.spread(draws), *bootstrap.interval(draws, level))


def risk_aversion(gain_sums, counts, prices, level: float, label: str) -> dict:
    """The price of the first largest summed gain, with the spread and band of the best price of each draw."""
    price, _, at_limit = fit.best(gain_sums.sum(axis=0), prices)
    draws = np.asarray(prices, dtype=float)[np.argmax(bootstrap.block_sums(counts, gain_sums), axis=1)]
    spread, low, high = _band(draws, level, label)
    return {"risk_aversion": price, "risk_aversion_spread": spread, "risk_aversion_low": low,
            "risk_aversion_high": high, "at_search_limit": at_limit}


def sharpe_ratio(scale_sums, counts, level: float, label: str) -> dict:
    """sum(l z) / sum(l^2) from per-date sums of [l z, l^2], not floored, with its spread and band."""
    total, draws = scale_sums.sum(axis=0), bootstrap.block_sums(counts, scale_sums)
    spread, low, high = _band(draws[:, 0] / draws[:, 1], level, label)
    return {"sharpe": float(total[0] / total[1]), "sharpe_spread": spread, "sharpe_low": low, "sharpe_high": high}


def sharpe_values(rows, scale) -> np.ndarray:
    """[l z, l^2, 1] of each row, rows x 3, l the scale of the row."""
    return np.column_stack([scale * rows["z"].to_numpy(dtype=float), scale**2, np.ones(len(rows))])


def raw_moments(rows, slices, cap) -> tuple:
    """(mean, variance) of the log return over the forward under the raw density, one per row; missing where not
    tilted."""
    tilt = tilts.tilted_rows(rows, slices, 0.0, cap, pd.DataFrame(index=rows.index))
    return tilt["mean_log_return"].to_numpy(dtype=float), tilt["variance_log_return"].to_numpy(dtype=float)


def moment_sums(rows, mean, variance, mask, dates) -> tuple:
    """(per-date sums of [mu, k_T, tau, (k_T - mu)^2, v], rows used) over the rows of mask that have mu.

    k_T = ln(close / forward), tau in years.
    """
    used = mask & np.isfinite(mean)
    log_return = np.log(rows["close"].to_numpy(dtype=float) / rows["forward"].to_numpy(dtype=float))
    bad = used & ~(np.isfinite(variance) & np.isfinite(log_return))
    if bad.any():
        raise ValueError(f"{int(bad.sum())} rows with a mean lack a finite variance or log return")
    tau = rows["tau_years"].to_numpy(dtype=float)
    values = np.column_stack([mean, log_return, tau, (log_return - mean) ** 2, variance])
    return group_sums(values, rows, used, dates), int(used.sum())


def _trade_dates(rows, mask) -> int:
    """How many dates hold a row of mask."""
    return int(rows.loc[mask, "asof_date"].nunique())


def price_of_risk_table(rows, groups: list, gains, scale, dates, counts, prices, level: float) -> pd.DataFrame:
    """One line per group: rows, trade dates, the risk aversion over the rows with gains and the Sharpe ratio."""
    has_gain = np.isfinite(gains).all(axis=1)
    scale_values = sharpe_values(rows, scale)[:, :2]
    lines = []
    for kind, text, mask in groups:
        label = f"{kind} {text}"
        if not (mask & has_gain).any():
            raise ValueError(f"{label}: no row has power gains")
        power = risk_aversion(group_sums(gains, rows, mask & has_gain, dates), counts, prices, level, label)
        sharpe = sharpe_ratio(group_sums(scale_values, rows, mask, dates), counts, level, label)
        lines.append({"group_kind": kind, "group": text, "rows": int(mask.sum()),
                      "trade_dates": _trade_dates(rows, mask), **power, **sharpe})
    return pd.DataFrame(lines)


def premium_table(rows, groups: list, moments: dict, dates, counts, level: float) -> pd.DataFrame:
    """One line per density and group: years, implied and realised premium per year, their gap with spread and band."""
    lines = []
    for density, (mean, variance) in moments.items():
        for kind, text, mask in groups:
            sums, used = moment_sums(rows, mean, variance, mask, dates)
            if used == 0:
                raise ValueError(f"{density} has no mean on the rows of {kind} {text}")
            total, draws = sums.sum(axis=0), bootstrap.block_sums(counts, sums)
            implied, realised = total[0] / total[2], total[1] / total[2]
            spread, low, high = _band((draws[:, 1] - draws[:, 0]) / draws[:, 2], level, f"{density} {kind} {text}")
            lines.append({"density": density, "group_kind": kind, "group": text, "rows": used, "years": total[2],
                          "implied": implied, "realised": realised, "gap": realised - implied,
                          "gap_spread": spread, "gap_low": low, "gap_high": high})
    return pd.DataFrame(lines)


def variance_ratio_table(rows, groups: list, moments: dict, dates, counts, level: float) -> pd.DataFrame:
    """One line per density and group: sum((k_T - mu)^2) / sum(v) with its band."""
    lines = []
    for density, (mean, variance) in moments.items():
        for kind, text, mask in groups:
            sums, used = moment_sums(rows, mean, variance, mask, dates)
            if used == 0:
                raise ValueError(f"{density} has no mean on the rows of {kind} {text}")
            total, draws = sums.sum(axis=0), bootstrap.block_sums(counts, sums)
            _, low, high = _band(draws[:, 3] / draws[:, 4], level, f"{density} {kind} {text}")
            lines.append({"density": density, "group_kind": kind, "group": text, "rows": used,
                          "ratio": total[3] / total[4], "ratio_low": low, "ratio_high": high})
    return pd.DataFrame(lines)


def power_curve(gain_sums, row_sums, counts) -> tuple:
    """(mean gain at each price, draws x prices) from per-date sums of gains and of rows (dates x 1)."""
    gains = np.vstack([gain_sums.sum(axis=0), bootstrap.block_sums(counts, gain_sums)])
    rows = np.vstack([row_sums.sum(axis=0), bootstrap.block_sums(counts, row_sums)])
    curves = gains / rows
    return curves[0], curves[1:]


def sharpe_curve(value_sums, counts, sharpe_prices) -> tuple:
    """(mean gain at each price, draws x prices) from per-date sums of [l z, l^2, 1].

    gain at price lambda = lambda * mean(l z) - lambda^2 * mean(l^2) / 2.
    """
    totals = np.vstack([value_sums.sum(axis=0), bootstrap.block_sums(counts, value_sums)])
    mean_lz, mean_l2 = totals[:, 0] / totals[:, 2], totals[:, 1] / totals[:, 2]
    curves = np.outer(mean_lz, sharpe_prices) - np.outer(mean_l2, np.asarray(sharpe_prices) ** 2) / 2
    return curves[0], curves[1:]


def _curve_lines(method: str, kind: str, text: str, prices, estimate, draws, level: float) -> list:
    """One line per price of a gain curve, with the band of its draws at that price."""
    _check_finite(draws, f"{method} {kind} {text}")
    bands = [bootstrap.interval(draws[:, column], level) for column in range(len(prices))]
    return [{"method": method, "group_kind": kind, "group": text, "price_of_risk": float(price), "gain": float(gain),
             "gain_low": low, "gain_high": high} for price, gain, (low, high) in zip(prices, estimate, bands)]


def gain_by_price_table(rows, groups: list, gains, scale, dates, counts, prices, sharpe_prices,
                        level: float) -> pd.DataFrame:
    """The mean gain at every price of each group: power over the rows with gains, then sharpe over every row."""
    has_gain = np.isfinite(gains).all(axis=1)
    ones = np.ones((len(rows), 1))
    values = sharpe_values(rows, scale)
    power_lines, sharpe_lines = [], []
    for kind, text, mask in groups:
        used = mask & has_gain
        curve = power_curve(group_sums(gains, rows, used, dates), group_sums(ones, rows, used, dates), counts)
        power_lines += _curve_lines(POWER, kind, text, prices, *curve, level)
        curve = sharpe_curve(group_sums(values, rows, mask, dates), counts, sharpe_prices)
        sharpe_lines += _curve_lines(SHARPE, kind, text, sharpe_prices, *curve, level)
    return pd.DataFrame(power_lines + sharpe_lines)
