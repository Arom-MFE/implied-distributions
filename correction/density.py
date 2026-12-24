"""The corrected density of one expiry: the raw density of a stored slice reweighted by the curve or tilt in force."""
import numpy as np

from correction import curves, power, store
from correction.methods import METHODS
from datapull import storage, trading_calendar
from datapull.roots import SETTLEMENT
from evaluation import store as evaluation_store
from rnd.pipeline import OK
from rnd.store import density_from_row, distribution_from_row

RAW = "raw"
CORRECTED = "corrected"
# quantile levels of the summary, by name
LEVELS = {"median": 0.50, "quantile_05": 0.05, "quantile_95": 0.95}
# the method each tilt's density is rebuilt with: the sharpe shift is a normal curve with stretch 1
TILT_DENSITY_METHODS = {store.POWER_METHOD: store.POWER_METHOD, store.SHARPE_METHOD: store.NORMAL_METHOD}


def param_names(method_name: str) -> tuple:
    """The parameter names of a method in their stored order; raise on an unknown method."""
    if method_name == store.POWER_METHOD:
        return power.PARAM_NAMES
    if method_name not in METHODS:
        raise ValueError(f"unknown method {method_name!r}; known: {[*METHODS, store.POWER_METHOD]}")
    return METHODS[method_name].PARAM_NAMES


def curve_params(curve_row, method_name: str) -> np.ndarray:
    """The curve's parameters in the method's param_names order, from one curves or row parameters row."""
    return np.array([curve_row[name] for name in param_names(method_name)], dtype=float)


def corrected_density(slice_row, params, method_name: str, strikes):
    """Corrected density per index point at strikes."""
    if method_name == store.POWER_METHOD:
        return power.density(slice_row, params, strikes)
    method = METHODS[method_name]
    # corrected density = raw density times the curve's density at the raw distribution
    return density_from_row(slice_row, strikes) * method.density(distribution_from_row(slice_row, strikes), params)


def corrected_distribution(slice_row, params, method_name: str, strikes):
    """Corrected chance of ending at or below strikes."""
    if method_name == store.POWER_METHOD:
        return power.distribution(slice_row, params, strikes)
    # corrected distribution = the curve's distribution at the raw distribution
    return METHODS[method_name].distribution(distribution_from_row(slice_row, strikes), params)


def quantiles(strikes, distribution_values, levels) -> np.ndarray:
    """The strike at each level by linear interpolation of the distribution on strikes; raise for a level not reached."""
    strikes, values, levels = (np.asarray(array, dtype=float) for array in (strikes, distribution_values, levels))
    if strikes.ndim != 1 or strikes.shape != values.shape or not (np.diff(strikes) > 0).all():
        raise ValueError("strikes must rise strictly and hold one distribution value each")
    # np.interp needs values that never fall; a missing value fails this test too
    if not (np.diff(values) >= 0).all():
        raise ValueError("the distribution is missing or falls somewhere on the strikes")
    outside = (levels < values[0]) | (levels > values[-1])
    if outside.any():
        raise ValueError(
            f"levels {levels[outside].tolist()} are not reached on the strikes, "
            f"where the distribution runs from {values[0]:.6g} to {values[-1]:.6g}"
        )
    return np.interp(levels, values, strikes)


def summary(slice_row, params, method_name: str, strikes) -> dict:
    """For raw and corrected: median, 5% and 95% quantiles in index points on strikes, and the chance below the forward."""
    forward = slice_row["forward"]
    distributions = {
        RAW: (distribution_from_row(slice_row, strikes), distribution_from_row(slice_row, forward)),
        CORRECTED: (corrected_distribution(slice_row, params, method_name, strikes),
                    corrected_distribution(slice_row, params, method_name, forward)),
    }
    result = {}
    for side, (on_strikes, at_forward) in distributions.items():
        levels = quantiles(strikes, on_strikes, list(LEVELS.values()))
        result[side] = {**dict(zip(LEVELS, (float(value) for value in levels))), "below_forward": float(at_forward)}
    return result


def _common_settle(roots: list) -> str:
    """The one settle type of the roots; raise when they differ, since the distance of an expiry depends on it."""
    settles = sorted({SETTLEMENT[root] for root in roots})
    if len(settles) != 1:
        raise ValueError(f"roots {roots} settle {settles}; the distance needs one settle type")
    return settles[0]


def _curve_in_force(output_dir, evaluation_name, source_run, correction_name, roots, day, expiration):
    """(method name, curves row) in force for one expiry of a curve correction; raise unless its status is ok."""
    folder = store.correction_folder(output_dir, evaluation_name, source_run, correction_name)
    args = storage.read_spec(folder, store.ASSET, evaluation_store.roots_folder(roots), store.NAME)["args"]
    start = trading_calendar.parse_date(args["history_start"])
    if day < start:
        raise ValueError(f"trade date {day} lies before the history start {start} of {correction_name}")
    distance = trading_calendar.sessions_to_expiry(day, expiration, _common_settle(roots))
    table = store.load_curves(output_dir, evaluation_name, source_run, correction_name, roots, start, day)
    row = curves.curve_for(table, [day], [distance]).iloc[0]
    if row["status"] != OK:
        raise ValueError(f"{correction_name} has no ok curve in force on {day} at distance {distance}: "
                         f"status {row['status']!r}")
    return args["method"], row


def _tilt_method(output_dir, evaluation_name, source_run, correction_name, roots) -> str:
    """The method a tilt correction's density is rebuilt with, from its stored settings."""
    method = store.read_tilt_settings(output_dir, evaluation_name, source_run, correction_name, roots)["method"]
    if method not in TILT_DENSITY_METHODS:
        raise ValueError(f"{correction_name} names tilt method {method!r}; known: {list(TILT_DENSITY_METHODS)}")
    return TILT_DENSITY_METHODS[method]


def _parameters_row(method_name, output_dir, evaluation_name, source_run, correction_name, roots, day, expiration):
    """The stored row parameters of one expiry of a state or tilt correction; raise when it has none."""
    stored = store.load_params(output_dir, evaluation_name, source_run, correction_name, roots, day, day)
    match = stored[stored["expiration"] == expiration]
    if len(match) != 1:
        raise ValueError(f"{correction_name} holds {len(match)} row parameters for {day}, expiration {expiration}")
    row = match.iloc[0]
    if not all(np.isfinite(float(row[name])) for name in param_names(method_name)):
        raise ValueError(f"{correction_name} has no parameters in force on {day} for expiration {expiration}: "
                         f"reason {row['reason']!r}")
    return row


def parameters_in_force(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list,
                        asof_date, expiration: str) -> dict:
    """The method, fit date and parameters in PARAM_NAMES order in force for one stored expiry, for any method."""
    day = trading_calendar.parse_date(asof_date)
    expiry = (output_dir, evaluation_name, source_run, correction_name, roots, day, expiration)
    settings = (output_dir, evaluation_name, source_run, correction_name, roots)
    # a tilt folder also holds a fits folder, so the tilt is tested before the state correction
    if store.holds_curves(output_dir, evaluation_name, source_run, correction_name):
        method_name, row = _curve_in_force(*expiry)
    elif store.holds_tilt(output_dir, evaluation_name, source_run, correction_name):
        method_name = _tilt_method(*settings)
        row = _parameters_row(method_name, *expiry)
    elif store.holds_state_or_fits(output_dir, evaluation_name, source_run, correction_name):
        method_name = store.read_state_settings(*settings)["method"]
        row = _parameters_row(method_name, *expiry)
    else:
        raise ValueError(f"{store.source_name(source_run, correction_name)} holds neither curves nor fits; run "
                         f"scripts/run_correction.py, scripts/run_state_correction.py or "
                         f"scripts/run_tilt_correction.py first")
    return {"method": method_name, "fit_date": row["fit_date"], "params": curve_params(row, method_name)}
