"""One pooled price of risk per fit date, held fixed or learned from closed expiries, each row's parameters and the
corrected rows, for the power tilt and the Sharpe shift.
"""
import math
import numbers
import re

import numpy as np
import pandas as pd

from correction import apply, store, training
from correction import power
from correction.curves import TOO_FEW_ROWS
from correction.fits import IN_FORCE_COLUMNS, fit_for
from correction.normal import fit as normal_fit
from correction.power import fit
from correction.power.curve import LAST_QUOTE
from datapull import trading_calendar
from evaluation import rows as evaluation_rows
from evaluation import store as evaluation_store
from evaluation.measures import SAMPLES
from evaluation.sample import DATE_PATTERN
from rnd import pipeline
from rnd import store as rnd_store

KEY_COLUMNS = ["root", "asof_date", "expiration"]
TILT_COLUMNS = ["log_cap", "log_normaliser", "mean_log_return", "variance_log_return", "largest_fall"]
# settings of a tilt run; every key is checked whatever the method and kind of price, and each method reads the keys
# USED_SETTINGS names for a fixed or a learned price of risk
SETTING_KEYS = (
    "price_of_risk", "refit", "first_fit_date", "cap", "sessions_per_year",
    "training_sample", "min_training_rows", "search_limit", "search_step",
)
METHODS = (store.POWER_METHOD, store.SHARPE_METHOD)
FIXED = "fixed"
LEARNED = "learned"
USED_SETTINGS = {
    store.POWER_METHOD: {
        FIXED: ("price_of_risk", "refit", "first_fit_date", "cap"),
        LEARNED: ("price_of_risk", "refit", "first_fit_date", "cap", "training_sample", "min_training_rows",
                  "search_limit", "search_step"),
    },
    store.SHARPE_METHOD: {
        FIXED: ("price_of_risk", "refit", "first_fit_date", "sessions_per_year"),
        LEARNED: ("price_of_risk", "refit", "first_fit_date", "sessions_per_year", "training_sample",
                  "min_training_rows"),
    },
}
# status of a learned power fit whose best price is the last of the search grid; such a fit corrects no row
AT_SEARCH_LIMIT = "at the search limit"
# the settings take a cap level strictly above this; a row whose level is reached at or below the forward has NO_CAP
MIN_CAP_LEVEL = 0.5
NO_CAP = "no cap above the forward"
FIT_COUNT_COLUMNS = ["training_rows", "training_trade_dates", "rows_left_out"]
FIT_COLUMNS = [
    "roots", "fit_date", "status", *FIT_COUNT_COLUMNS, "first_training_asof_date", "last_training_settlement",
    "price_of_risk", "training_gain",
]
# the row parameters table: the row's keys, the fit in force, its price of risk, the method's columns and the reason
PARAMETER_KEY_COLUMNS = [*KEY_COLUMNS, "sessions_to_expiry"]
METHOD_COLUMNS = {
    store.POWER_METHOD: ["log_cap", "log_normaliser", "mean_log_return", "variance_log_return"],
    store.SHARPE_METHOD: ["shift", "stretch"],
}


def aligned_slices(output_dir, source_run: str, roots: list, rows, start, end) -> pd.DataFrame:
    """The slices row of each row in the rows' order and on their index, matched on root, asof_date and expiration."""
    columns = evaluation_rows.slice_columns()
    slices = pd.concat(
        [rnd_store.load_slices(output_dir, source_run, root, start, end, columns=columns) for root in roots],
        ignore_index=True,
    )
    doubled = slices.duplicated(KEY_COLUMNS, keep=False)
    if doubled.any():
        raise ValueError(f"{int(doubled.sum())} slices rows of {source_run} share root, asof_date and expiration")
    matched = rows[KEY_COLUMNS].reset_index(drop=True).merge(slices, on=KEY_COLUMNS, how="left", indicator=True)
    missing = (matched["_merge"] != "both").to_numpy()
    if missing.any():
        raise ValueError(f"{int(missing.sum())} of {len(rows)} rows have no slice in {source_run}, {start} to {end}")
    row_forward, slice_forward = rows["forward"].to_numpy(dtype=float), matched["forward"].to_numpy(dtype=float)
    differ = ~((row_forward == slice_forward) | (np.isnan(row_forward) & np.isnan(slice_forward)))
    if differ.any():
        raise ValueError(f"{int(differ.sum())} rows have a forward other than their slice's")
    matched = matched.drop(columns="_merge")
    matched.index = rows.index
    return matched


def _per_row(values, rows, name: str) -> np.ndarray:
    """values as one float per row: a number repeated, a Series on the rows' index, or an array of the rows' length."""
    if isinstance(values, numbers.Real) and not isinstance(values, bool):
        return np.full(len(rows), float(values))
    if isinstance(values, pd.Series) and not values.index.equals(rows.index):
        raise ValueError(f"{name} is a Series on an index other than the rows'")
    array = np.asarray(values, dtype=float)
    if array.shape != (len(rows),):
        raise ValueError(f"{name} must be a number or one value per row ({len(rows)}), got shape {array.shape}")
    return array


def _check_inputs(rows, slices, strikes) -> None:
    """Raise unless slices and strikes sit on the rows' index and no strikes column reuses a tilt column name."""
    if not slices.index.equals(rows.index):
        raise ValueError("slices must be on the rows' index, as aligned_slices returns them")
    if not strikes.index.equals(rows.index):
        raise ValueError("strikes must be a frame on the rows' index")
    reused = [name for name in strikes.columns if name in TILT_COLUMNS]
    if reused:
        raise ValueError(f"strikes columns {reused} reuse tilt column names")


def _usable_sd(rows, usable) -> np.ndarray:
    """At-the-money standard deviation of each usable row; raise where its total variance is not finite and above 0."""
    total_variance = rows["atm_total_variance"].to_numpy(dtype=float)
    bad = usable & ~(np.isfinite(total_variance) & (total_variance > 0))
    if bad.any():
        raise ValueError(f"atm_total_variance is not finite and above 0 on {int(bad.sum())} rows to tilt")
    return np.sqrt(np.where(usable, total_variance, np.nan))


def _usable_by_smile(slices, usable) -> list:
    """(smile module, row positions, parameters of shape (parameters, rows)) for the usable rows of each smile."""
    smiles = slices["smile"].to_numpy()
    groups = []
    for name in pd.unique(smiles[usable]):
        if name not in pipeline.SMILES:
            raise ValueError(f"smile {name!r} is not one of {list(pipeline.SMILES)}")
        smile = pipeline.SMILES[name]
        row_positions = np.flatnonzero(usable & (smiles == name))
        params = slices[list(smile.PARAM_NAMES)].to_numpy(dtype=float)[row_positions].T
        groups.append((smile, row_positions, params))
    return groups


def _fill_chunk(out: dict, inputs: dict, cap, smile, params, chunk) -> None:
    """Tilt the rows at positions chunk, which share smile, and write the results into out at those positions."""
    forward, sd = inputs["forward"][chunk], inputs["sd"][chunk]
    cells = power.raw_cells(forward, sd, smile, params)
    caps = power.log_cap(cap, cells, inputs["k_max"][chunk]) if inputs["caps"] is None else inputs["caps"][chunk]
    keep = ~np.isnan(caps)
    if not keep.any():
        return
    if not keep.all():
        cells = {name: values if name == "x" else values[keep] for name, values in cells.items()}
    result = power.tilted(
        cells, caps[keep], inputs["price"][chunk][keep], forward[keep], sd[keep], smile, params[:, keep],
        inputs["strikes"][chunk][keep],
    )
    done = chunk[keep]
    out["log_cap"][done] = caps[keep]
    out["largest_fall"][done] = cells["largest_fall"]
    for name in ("log_normaliser", "mean_log_return", "variance_log_return"):
        out[name][done] = result[name]
    for column, name in enumerate(inputs["strike_names"]):
        out[name][done] = result["chances"][:, column]


def tilted_rows(rows, slices, price_of_risk, cap, strikes) -> pd.DataFrame:
    """TILT_COLUMNS and one chance column per strikes column on the rows' index; missing on rows not tilted.

    price_of_risk is a number or one value per row; cap is "last_quote", a level, or one log cap per row.
    """
    _check_inputs(rows, slices, strikes)
    price = _per_row(price_of_risk, rows, "price_of_risk")
    caps = None if isinstance(cap, (str, numbers.Real)) else _per_row(cap, rows, "cap")
    usable = (rows["status"] == pipeline.OK).to_numpy() & np.isfinite(price)
    if caps is not None:
        usable &= ~np.isnan(caps)
    inputs = {
        "forward": rows["forward"].to_numpy(dtype=float), "k_max": rows["k_max"].to_numpy(dtype=float),
        "sd": _usable_sd(rows, usable), "price": price, "caps": caps,
        "strikes": strikes.to_numpy(dtype=float), "strike_names": list(strikes.columns),
    }
    out = {name: np.full(len(rows), np.nan) for name in [*TILT_COLUMNS, *strikes.columns]}
    for smile, row_positions, params in _usable_by_smile(slices, usable):
        for first in range(0, len(row_positions), power.CHUNK_ROWS):
            chunk = slice(first, first + power.CHUNK_ROWS)
            _fill_chunk(out, inputs, cap, smile, params[:, chunk], row_positions[chunk])
    no_cap = usable & np.isnan(out["log_cap"])
    if no_cap.any():
        print(f"tilted_rows: {int(no_cap.sum())} ok rows left missing: their log cap is missing or not above 0")
    return pd.DataFrame(out, index=rows.index)


def _gain_chunk(out, inputs: dict, cap, smile, params, chunk, prices) -> None:
    """Gains at every price of the rows at positions chunk, which share smile, written into out at those positions."""
    cells = power.raw_cells(inputs["forward"][chunk], inputs["sd"][chunk], smile, params)
    caps = power.log_cap(cap, cells, inputs["k_max"][chunk])
    keep = ~np.isnan(caps)
    if not keep.any():
        return
    kept_cells = {"k": cells["k"][keep], "mass": cells["mass"][keep]}
    log_normalisers = power.log_normalisers(kept_cells, caps[keep], prices)
    capped_outcome = np.minimum(inputs["log_return"][chunk][keep], caps[keep])
    out[chunk[keep]] = fit.gains(log_normalisers, capped_outcome, prices)


def search_gains(rows, slices, cap, prices) -> np.ndarray:
    """Log score gain of each row at each price, shape (rows, prices) in the rows' order.

    Missing on rows without a fitted density, a close or a log cap above 0; cap is "last_quote" or a level.
    """
    if not slices.index.equals(rows.index):
        raise ValueError("slices must be on the rows' index, as aligned_slices returns them")
    prices = np.asarray(prices, dtype=float)
    close = rows["close"].to_numpy(dtype=float)
    usable = (rows["status"] == pipeline.OK).to_numpy() & np.isfinite(close)
    forward = rows["forward"].to_numpy(dtype=float)
    inputs = {
        "forward": forward, "k_max": rows["k_max"].to_numpy(dtype=float), "sd": _usable_sd(rows, usable),
        "log_return": np.log(close / forward),
    }
    out = np.full((len(rows), len(prices)), np.nan)
    for smile, row_positions, params in _usable_by_smile(slices, usable):
        for first in range(0, len(row_positions), power.CHUNK_ROWS):
            chunk = slice(first, first + power.CHUNK_ROWS)
            _gain_chunk(out, inputs, cap, smile, params[:, chunk], row_positions[chunk], prices)
    without = np.isnan(out).any(axis=1)
    if without.any():
        print(f"search_gains: {int(without.sum())} of {len(rows)} rows have no gains: "
              f"{int((~usable).sum())} lack a fitted density or a close, "
              f"{int((usable & without).sum())} lack a log cap above 0")
    return out


def _is_finite_number(value) -> bool:
    """True for a finite int or float; bools are refused."""
    return isinstance(value, numbers.Real) and not isinstance(value, bool) and math.isfinite(value)


def _first_fit_date_problems(value) -> list:
    """Problems with first_fit_date: not YYYY-MM-DD text, outside the loaded calendar, or not an NYSE session."""
    if not isinstance(value, str) or not re.fullmatch(DATE_PATTERN, value):
        return [f"first_fit_date must be 'YYYY-MM-DD' text, got {value!r}"]
    try:
        is_session = trading_calendar.session_on(value) is not None
    except ValueError as error:
        return [f"first_fit_date {value!r}: {error}"]
    return [] if is_session else [f"first_fit_date {value} is not an NYSE session"]


def _price_and_refit_problems(settings: dict) -> list:
    """Problems with price_of_risk and refit: a number is fitted once, a learned price takes either refit."""
    problems = []
    price = settings.get("price_of_risk")
    is_number = _is_finite_number(price) and price >= 0
    if "price_of_risk" in settings and not (is_number or (isinstance(price, str) and price == LEARNED)):
        problems.append(f"price_of_risk must be {LEARNED!r} or a finite number of at least 0, got {price!r}")
    refit = settings.get("refit")
    if "refit" in settings and refit not in training.REFITS:
        problems.append(f"refit must be one of {list(training.REFITS)}, got {refit!r}")
    elif "refit" in settings and is_number and refit != training.ONCE:
        problems.append(f"refit must be {training.ONCE!r} for a fixed price of risk, got {refit!r}")
    return problems


def _learning_problems(settings: dict) -> list:
    """Problems with training_sample, min_training_rows, search_limit and search_step."""
    problems = []
    sample = settings.get("training_sample")
    if "training_sample" in settings and not (isinstance(sample, str) and sample in SAMPLES):
        problems.append(f"training_sample must be one of {list(SAMPLES)}, got {sample!r}")
    least = settings.get("min_training_rows")
    if "min_training_rows" in settings and not (
            isinstance(least, numbers.Integral) and not isinstance(least, bool) and least >= 1):
        problems.append(f"min_training_rows must be an int of at least 1, got {least!r}")
    if "search_limit" in settings and "search_step" in settings:
        try:
            fit.prices(settings["search_limit"], settings["search_step"])
        except ValueError as error:
            problems.append(str(error))
    return problems


def _value_problems(settings: dict) -> list:
    """Problems with each setting present, whatever the method."""
    problems = _price_and_refit_problems(settings) + _learning_problems(settings)
    if "first_fit_date" in settings:
        problems += _first_fit_date_problems(settings["first_fit_date"])
    cap = settings.get("cap")
    is_level = _is_finite_number(cap) and MIN_CAP_LEVEL < cap < 1
    if "cap" in settings and not (is_level or (isinstance(cap, str) and cap == LAST_QUOTE)):
        problems.append(f"cap must be {LAST_QUOTE!r} or a number strictly between {MIN_CAP_LEVEL} and 1, got {cap!r}")
    year = settings.get("sessions_per_year")
    if "sessions_per_year" in settings and not (
            isinstance(year, numbers.Integral) and not isinstance(year, bool) and year >= 1):
        problems.append(f"sessions_per_year must be an int of at least 1, got {year!r}")
    return problems


def validate_settings(method, settings) -> None:
    """Raise one ValueError listing every problem with the method and the tilt settings."""
    problems = []
    if method not in METHODS:
        problems.append(f"method must be one of {list(METHODS)}, got {method!r}")
    if not isinstance(settings, dict):
        problems.append(f"tilt settings must be a dict with keys {list(SETTING_KEYS)}, got {type(settings).__name__}")
    else:
        missing = [key for key in SETTING_KEYS if key not in settings]
        unknown = [key for key in settings if key not in SETTING_KEYS]
        if missing:
            problems.append(f"missing keys {missing}")
        if unknown:
            problems.append(f"unknown keys {unknown}")
        problems += _value_problems(settings)
    if problems:
        raise ValueError("tilt settings have problems:\n  " + "\n  ".join(problems))


def _kind(settings: dict) -> str:
    """LEARNED when the price of risk is learned, else FIXED."""
    price = settings["price_of_risk"]
    return LEARNED if isinstance(price, str) and price == LEARNED else FIXED


def used_settings(method: str, settings: dict) -> dict:
    """The settings the run reads for method and kind of price, in SETTING_KEYS order; saved with the stored tables."""
    validate_settings(method, settings)
    used = USED_SETTINGS[method][_kind(settings)]
    return {key: settings[key] for key in SETTING_KEYS if key in used}


def _learning_sample(rows, settings: dict):
    """Mask of the training sample's rows in the rows' order; raise if one of them has no z."""
    flagged = rows[SAMPLES[settings["training_sample"]]].astype(bool).to_numpy()
    without_z = flagged & rows["z"].isna().to_numpy()
    if without_z.any():
        raise ValueError(f"{int(without_z.sum())} rows of the {settings['training_sample']} sample have no z")
    return flagged


def _power_fit(gains, used, prices) -> tuple:
    """(status, price of risk, mean gain) of the power tilt over the used rows of the sample's gains."""
    price, summed_gain, at_limit = fit.best(gains[used].sum(axis=0), prices)
    return (AT_SEARCH_LIMIT if at_limit else pipeline.OK), price, summed_gain / int(used.sum())


def _sharpe_fit(scale, z, used) -> tuple:
    """(status, Sharpe ratio, mean gain) over the used rows; ratio = max(0, sum(l z) / sum(l^2))."""
    scale, z = scale[used], z[used]
    ratio = max(0.0, float(np.sum(scale * z) / np.sum(scale**2)))
    # gain of a normal shifted by t = ratio * l over the standard normal at z
    shift = ratio * scale
    return pipeline.OK, ratio, float(np.mean(shift * z - shift**2 / 2))


def _learned_record(sample, closed, has_gain) -> dict:
    """Counts and dates of one fit date's training rows; the status, price and gain are set by the caller."""
    used = sample[closed & has_gain]
    return {
        "training_rows": int(closed.sum()), "training_trade_dates": int(used["asof_date"].nunique()),
        "rows_left_out": int((closed & ~has_gain).sum()),
        "first_training_asof_date": used["asof_date"].min() if len(used) else None,
        "last_training_settlement": used["settlement_date"].max() if len(used) else None,
        "status": TOO_FEW_ROWS, "price_of_risk": np.nan, "training_gain": np.nan,
    }


def _learned_fits(rows, slices, fit_dates: list, method: str, settings: dict, roots: list) -> pd.DataFrame:
    """One fits row per fit date, each learned from the sample rows whose contract settled before it."""
    flagged = _learning_sample(rows, settings)
    sample = rows[flagged]
    if method == store.POWER_METHOD:
        prices = fit.prices(settings["search_limit"], settings["search_step"])
        gains = search_gains(sample, slices[flagged], settings["cap"], prices)
        has_gain = np.isfinite(gains).all(axis=1)
    else:
        scale, z = normal_fit.scale(sample, settings), sample["z"].to_numpy(dtype=float)
        has_gain = np.ones(len(sample), dtype=bool)
    records = []
    for fit_date in fit_dates:
        closed = (sample["settlement_date"] < fit_date).to_numpy(dtype=bool)
        record = _learned_record(sample, closed, has_gain)
        used = closed & has_gain
        if used.sum() >= settings["min_training_rows"]:
            result = _power_fit(gains, used, prices) if method == store.POWER_METHOD else _sharpe_fit(scale, z, used)
            record.update(zip(("status", "price_of_risk", "training_gain"), result))
        records.append({"roots": evaluation_store.roots_folder(roots), "fit_date": fit_date, **record})
    fits = pd.DataFrame(records, columns=FIT_COLUMNS)
    return fits.astype({column: "int64" for column in FIT_COUNT_COLUMNS})


def fit_all(rows, slices, fit_dates: list, method: str, settings: dict, roots: list) -> pd.DataFrame:
    """One fits row per fit date in FIT_COLUMNS order; a fixed price reads no rows, a learned one closed expiries."""
    validate_settings(method, settings)
    if _kind(settings) == LEARNED:
        return _learned_fits(rows, slices, fit_dates, method, settings, roots)
    if len(fit_dates) != 1:
        raise ValueError(f"a fixed price of risk is fitted on one fit date, got {len(fit_dates)}")
    record = {
        "roots": evaluation_store.roots_folder(roots), "fit_date": fit_dates[0], "status": pipeline.OK,
        **{column: 0 for column in FIT_COUNT_COLUMNS}, "first_training_asof_date": None,
        "last_training_settlement": None, "price_of_risk": float(settings["price_of_risk"]), "training_gain": np.nan,
    }
    return pd.DataFrame([record], columns=FIT_COLUMNS).astype({column: "int64" for column in FIT_COUNT_COLUMNS})


def _power_columns(rows, slices, price, cap) -> tuple:
    """(the tilt's params columns, values) of the power tilt at price on every row; values on the rows' index."""
    strikes = pd.DataFrame({"u": rows["close"], "q_forward": rows["forward"], "q_spot": rows["spot"]}, index=rows.index)
    tilt = tilted_rows(rows, slices, price, cap, strikes)
    log_return = np.log(rows["close"].to_numpy(dtype=float) / rows["forward"].to_numpy(dtype=float))
    gain = power.log_gain(log_return, tilt["log_cap"].to_numpy(), price, tilt["log_normaliser"].to_numpy())
    values = tilt[["u", "q_forward", "q_spot"]].assign(log_density_gain=gain, largest_fall=tilt["largest_fall"])
    return {column: tilt[column].to_numpy() for column in METHOD_COLUMNS[store.POWER_METHOD]}, values


def _reasons(rows, in_force, missing_cap) -> np.ndarray:
    """Why each row is or is not corrected; the first matching reason wins."""
    status = in_force["status"].to_numpy(dtype=object)
    return np.select(
        [rows["u"].isna().to_numpy(), in_force["fit_date"].isna().to_numpy(), status != pipeline.OK, missing_cap],
        [apply.NO_POSITION, apply.NO_FIT_DATE, status, NO_CAP],
        default=apply.CORRECTED,
    )


def row_parameters(rows, slices, fits, method: str, settings: dict) -> tuple:
    """(params, values) on the rows' index: the fit in force, the method's columns and the reason; values None for sharpe."""
    validate_settings(method, settings)
    in_force = fit_for(fits, rows["asof_date"])
    ok = (in_force["status"] == pipeline.OK).to_numpy(dtype=bool)
    price = np.where(ok, in_force["price_of_risk"].to_numpy(dtype=float), np.nan)
    if method == store.POWER_METHOD:
        columns, values = _power_columns(rows, slices, price, settings["cap"])
        missing_cap = np.isnan(columns["log_cap"])
    else:
        # shift = Sharpe ratio per year * sqrt(years to expiry), years counted in sessions
        years = rows["sessions_to_expiry"].to_numpy(dtype=float) / settings["sessions_per_year"]
        columns = {"shift": price * np.sqrt(years), "stretch": np.where(ok, 1.0, np.nan)}
        values = None
        missing_cap = np.zeros(len(rows), dtype=bool)
    reason = _reasons(rows, in_force, missing_cap)
    table = rows[PARAMETER_KEY_COLUMNS].assign(
        **{column: in_force[column] for column in [*IN_FORCE_COLUMNS, "price_of_risk"]}, **columns,
        reason=pd.Series(reason, index=rows.index, dtype="str"),
    )
    order = [*PARAMETER_KEY_COLUMNS, *IN_FORCE_COLUMNS, "price_of_risk", *METHOD_COLUMNS[method], "reason"]
    return table.astype({"training_rows": "Int64"})[order], values


def corrected_rows(rows, params, values, method: str, position_clip: float) -> pd.DataFrame:
    """The raw table corrected on the rows whose reason is corrected: the normal curve for sharpe, the tilt for power."""
    if method == store.SHARPE_METHOD:
        return apply.corrected_from_parameters(rows, params, store.NORMAL_METHOD, position_clip)
    if method != store.POWER_METHOD:
        raise ValueError(f"method must be one of {list(METHODS)}, got {method!r}")
    if not (params.index.equals(rows.index) and values.index.equals(rows.index)):
        raise ValueError("params and values must be on the rows' index, as row_parameters returns them")
    chosen = apply.corrected_mask(rows, params).to_numpy(dtype=bool)
    # corrected log density = raw log density + log gain of the tilt at the close
    log_density = rows["log_density"].to_numpy(dtype=float) + values["log_density_gain"].to_numpy(dtype=float)
    corrected = {"u": values["u"].to_numpy(dtype=float), "log_density": log_density,
                 **{column: values[column].to_numpy(dtype=float) for column in apply.CHANCE_COLUMNS}}
    return apply.corrected_from_values(rows, corrected, chosen, position_clip)


def _cases(frame) -> str:
    """The first few rows of frame as text, for error messages."""
    text = frame.head(apply.LISTED_CASES).to_string(index=False)
    return text + (f"\n... and {len(frame) - apply.LISTED_CASES} more" if len(frame) > apply.LISTED_CASES else "")


def check_no_look_ahead(rows, params, settings: dict) -> None:
    """Raise if a corrected row uses a fit date after its trade date, or a fit that trained on what it could not see.

    A fixed price of risk may train on no row; a learned one only on rows settled before the fit date and trade date.
    """
    if _kind(settings) == LEARNED:
        apply.check_no_look_ahead(rows, params)
        return
    corrected = apply.corrected_mask(rows, params).to_numpy(dtype=bool)
    cases = pd.DataFrame({
        "root": rows["root"], "asof_date": rows["asof_date"], "expiration": rows["expiration"],
        "fit_date": params["fit_date"], "training_rows": params["training_rows"],
    })[corrected]
    late_fit = (cases["fit_date"] > cases["asof_date"]).to_numpy(dtype=bool)
    # a fixed price of risk learns from no row; a missing count is treated as a fit that trained
    trained = (cases["training_rows"] != 0).fillna(True).to_numpy(dtype=bool)
    bad = late_fit | trained
    if bad.any():
        raise ValueError(
            f"price of risk {settings['price_of_risk']} held fixed, yet {int(bad.sum())} corrected rows look ahead: "
            f"fit_date after asof_date on {int(late_fit.sum())}, training_rows not 0 on {int(trained.sum())}\n"
            f"{_cases(cases[bad])}"
        )
