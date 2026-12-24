"""Chances of ending at or below five levels around the forward, under the raw density and under a stored correction.

Strikes, chances and outcomes are frames on the rows' index with one column per level, named by chance_column.
"""
import numbers

import numpy as np
import pandas as pd

from correction import apply, curves, store, tilts
from correction.methods import METHODS
from datapull import storage, trading_calendar
from evaluation import store as evaluation_store
from rnd import density, pipeline

KEY_COLUMNS = ["root", "asof_date", "expiration"]
# a recomputed power tilt must give the stored log normaliser this closely
NORMALISER_TOLERANCE = 1e-12


def chance_column(level) -> str:
    """The chance column of a whole-number level: chance_minus_2, chance_0, chance_plus_1."""
    if isinstance(level, bool) or not isinstance(level, numbers.Real) or not float(level).is_integer():
        raise ValueError(f"a level must be a whole number, got {level!r}")
    whole = int(level)
    if whole == 0:
        return "chance_0"
    return f"chance_plus_{whole}" if whole > 0 else f"chance_minus_{-whole}"


def level_strikes(rows, levels) -> pd.DataFrame:
    """Strike of each level on every row: forward * exp(level * s), s = sqrt(atm_total_variance)."""
    forward = rows["forward"].to_numpy(dtype=float)
    sd = np.sqrt(rows["atm_total_variance"].to_numpy(dtype=float))
    return pd.DataFrame({chance_column(level): forward * np.exp(level * sd) for level in levels}, index=rows.index)


def raw_chances(rows, slices, levels) -> pd.DataFrame:
    """Chance below each level under the fitted density, on rows with status ok; missing elsewhere."""
    if not slices.index.equals(rows.index):
        raise ValueError("slices must be on the rows' index, as tilts.aligned_slices returns them")
    strikes = level_strikes(rows, levels)
    values = strikes.to_numpy(dtype=float)
    ok = (rows["status"] == pipeline.OK).to_numpy()
    bad = ok & ~(np.isfinite(values) & (values > 0)).all(axis=1)
    if bad.any():
        raise ValueError(f"{int(bad.sum())} rows with a fitted density have a level strike not finite and above 0")
    forward = rows["forward"].to_numpy(dtype=float)
    smiles = slices["smile"].to_numpy()
    out = np.full(values.shape, np.nan)
    for name in pd.unique(smiles[ok]):
        if name not in pipeline.SMILES:
            raise ValueError(f"smile {name!r} is not one of {list(pipeline.SMILES)}")
        curve = pipeline.SMILES[name]
        at = np.flatnonzero(ok & (smiles == name))
        params = slices[list(curve.PARAM_NAMES)].to_numpy(dtype=float)[at].T
        for column in range(values.shape[1]):
            out[at, column] = density.cdf(values[at, column], forward[at], curve, params)
    return pd.DataFrame(out, index=rows.index, columns=strikes.columns)


def _check_same_keys(rows, table, label: str) -> None:
    """Raise unless table holds the keys of rows in the same order."""
    if len(table) != len(rows):
        raise ValueError(f"{label} holds {len(table)} rows and the rows {len(rows)}; they must hold the same keys")
    for column in KEY_COLUMNS:
        differ = table[column].to_numpy() != rows[column].to_numpy()
        if differ.any():
            raise ValueError(f"{label} and the rows differ in {column} on {int(differ.sum())} rows")


def _date_range(rows) -> tuple:
    """The first and last trade date of the rows."""
    return rows["asof_date"].min(), rows["asof_date"].max()


def _corrected(output_dir, evaluation_name, source_run, name, roots, rows) -> np.ndarray:
    """True on the rows whose u the stored corrected table of name holds."""
    table = store.load_rows(output_dir, evaluation_name, source_run, name, roots, *_date_range(rows),
                            columns=[*KEY_COLUMNS, "u"])
    _check_same_keys(rows, table, f"the corrected rows of {name}")
    return table["u"].notna().to_numpy()


def _stored_params(output_dir, evaluation_name, source_run, name, roots, rows) -> pd.DataFrame:
    """The stored row parameters of name, checked to hold the rows' keys in order."""
    params = store.load_params(output_dir, evaluation_name, source_run, name, roots, *_date_range(rows))
    _check_same_keys(rows, params, f"the row parameters of {name}")
    return params


def _curve_chances(output_dir, evaluation_name, source_run, name, roots, rows, raw, corrected) -> np.ndarray:
    """Raw chances moved by the curve in force on each corrected row, one curve at a time."""
    folder = store.correction_folder(output_dir, evaluation_name, source_run, name)
    args = storage.read_spec(folder, store.ASSET, evaluation_store.roots_folder(roots), store.NAME)["args"]
    method = METHODS[args["method"]]
    start = trading_calendar.parse_date(args["history_start"])
    table = store.load_curves(output_dir, evaluation_name, source_run, name, roots, start, _date_range(rows)[1])
    at = np.flatnonzero(corrected)
    assigned = curves.curve_for(table, rows["asof_date"].iloc[at], rows["sessions_to_expiry"].iloc[at])
    not_ok = (assigned["status"] != pipeline.OK).to_numpy()
    if not_ok.any():
        raise ValueError(f"{name}: {int(not_ok.sum())} corrected rows have no ok curve in force")
    params = assigned[list(method.PARAM_NAMES)].to_numpy(dtype=float)
    raw_values = raw.to_numpy(dtype=float)
    out = np.full(raw_values.shape, np.nan)
    for group in assigned.groupby(["fit_date", "distance"], sort=False).indices.values():
        rows_at, curve = at[group], params[group[0]]
        for column in range(raw_values.shape[1]):
            out[rows_at, column] = method.distribution(raw_values[rows_at, column], curve)
    return out


def _parameter_chances(output_dir, evaluation_name, source_run, name, roots, rows, raw, corrected,
                       method_name: str) -> np.ndarray:
    """Raw chances moved by each corrected row's own stored parameters."""
    method = METHODS[method_name]
    params = _stored_params(output_dir, evaluation_name, source_run, name, roots, rows)
    differ = (params["reason"] == apply.CORRECTED).to_numpy() != corrected
    if differ.any():
        raise ValueError(f"{name}: the stored reason and the corrected rows disagree on {int(differ.sum())} rows")
    at = np.flatnonzero(corrected)
    values = [params[column].to_numpy(dtype=float)[at] for column in method.PARAM_NAMES]
    missing = ~np.isfinite(np.column_stack(values)).all(axis=1)
    if missing.any():
        raise ValueError(f"{name}: {int(missing.sum())} corrected rows have no finite parameters")
    raw_values = raw.to_numpy(dtype=float)
    out = np.full(raw_values.shape, np.nan)
    for column in range(raw_values.shape[1]):
        out[at, column] = method.distribution(raw_values[at, column], values)
    return out


def _power_chances(output_dir, evaluation_name, source_run, name, roots, rows, slices, corrected,
                   levels) -> np.ndarray:
    """Chances under the power tilt rebuilt from each corrected row's stored price of risk and log cap."""
    params = _stored_params(output_dir, evaluation_name, source_run, name, roots, rows)
    chosen_rows, chosen_params = rows[corrected], params[corrected]
    strikes = level_strikes(chosen_rows, levels)
    tilt = tilts.tilted_rows(chosen_rows, slices[corrected], chosen_params["price_of_risk"].to_numpy(dtype=float),
                             chosen_params["log_cap"].to_numpy(dtype=float), strikes)
    difference = np.abs(tilt["log_normaliser"].to_numpy() - chosen_params["log_normaliser"].to_numpy(dtype=float))
    # a missing value on either side counts as a difference
    far = ~(difference <= NORMALISER_TOLERANCE)
    if far.any():
        raise ValueError(f"{name}: the rebuilt log normaliser differs from the stored one on {int(far.sum())} rows, "
                         f"by up to {np.nanmax(difference):.3g}")
    out = np.full((len(rows), len(levels)), np.nan)
    out[corrected] = tilt[list(strikes.columns)].to_numpy(dtype=float)
    return out


def correction_chances(output_dir, evaluation_name: str, source_run: str, name: str, roots: list, rows, slices, raw,
                       levels) -> pd.DataFrame:
    """Chance below each level under one stored correction, on the rows its stored table corrects; missing elsewhere."""
    columns = [chance_column(level) for level in levels]
    if not raw.index.equals(rows.index):
        raise ValueError("raw chances must be on the rows' index, as raw_chances returns them")
    raw = raw[columns]
    corrected = _corrected(output_dir, evaluation_name, source_run, name, roots, rows)
    common = (output_dir, evaluation_name, source_run, name, roots, rows)
    # a tilt folder also holds a fits folder, so the tilt is asked for before the state
    if store.holds_curves(output_dir, evaluation_name, source_run, name):
        values = _curve_chances(*common, raw, corrected)
    elif store.holds_tilt(output_dir, evaluation_name, source_run, name):
        method_name = store.read_tilt_settings(*common[:5])["method"]
        if method_name == store.POWER_METHOD:
            values = _power_chances(*common, slices, corrected, levels)
        elif method_name == store.SHARPE_METHOD:
            values = _parameter_chances(*common, raw, corrected, store.NORMAL_METHOD)
        else:
            raise ValueError(f"{name}: tilt method {method_name!r} is neither {store.POWER_METHOD} nor "
                             f"{store.SHARPE_METHOD}")
    elif store.holds_state_or_fits(output_dir, evaluation_name, source_run, name):
        method_name = store.read_state_settings(*common[:5])["method"]
        values = _parameter_chances(*common, raw, corrected, method_name)
    else:
        raise ValueError(f"{store.source_name(source_run, name)} holds no curves, tilt or state correction")
    without = corrected & np.isnan(values).any(axis=1)
    if without.any():
        raise ValueError(f"{name}: {int(without.sum())} corrected rows are left without a chance")
    return pd.DataFrame(values, index=rows.index, columns=columns)
