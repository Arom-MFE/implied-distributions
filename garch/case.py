"""One stored benchmark row rebuilt in memory: its distribution and density on a grid of index levels, by the calls the
run made, checked to equal the stored row and daily state exactly."""
import contextlib
import io
import math

import numpy as np
import pandas as pd

from correction import density
from correction import store as correction_store
from datapull import storage, trading_calendar
from evaluation import store as evaluation_store
from garch import returns, rows, simulate, store
from garch.run import date_task
from review import compare

# the values of the close that must equal the stored row
CHECKED_COLUMNS = ("u", "q_forward", "q_spot", "log_density")
VALUE_NAMES = ("u", "density", "q_forward", "q_spot")
# volatility in percent: 100 times the square root of a variance in return units squared
PERCENT = 100.0


def _quietly(load, *args):
    """load(*args) with the line the storage loaders print kept out of the output."""
    # fits are stored on fit dates only, so that line lists every other session as having no file by design
    with contextlib.redirect_stdout(io.StringIO()):
        return load(*args)


def _same(first, second) -> bool:
    """True when two stored values are equal, or both missing."""
    if pd.isna(first) and pd.isna(second):
        return True
    return first == second


def model_settings(output_dir, run_name: str, evaluation_name: str, source_run: str, roots: list) -> dict:
    """The model settings of run_name from its stored spec, with the series found through the benchmark rows' spec."""
    folder = store.benchmark_folder(output_dir, evaluation_name, source_run, run_name)
    try:
        rows_spec = storage.read_spec(folder, evaluation_store.ASSET, evaluation_store.roots_folder(roots),
                                      evaluation_store.NAME)
        model_spec = storage.read_spec(store.model_folder(output_dir, run_name), store.ASSET,
                                       rows_spec["args"]["series_symbol"], store.DAILY_NAME)
    except FileNotFoundError as error:
        raise ValueError(f"no stored spec of the benchmark {run_name} under evaluation {evaluation_name}: {error}; "
                         f"run scripts/run_garch.py first") from error
    if model_spec["method"] != store.METHOD:
        raise ValueError(f"the daily state spec of {run_name} was not written by {store.METHOD}: {model_spec!r}")
    return model_spec["args"]


def _fit_in_force(output_dir, run_name: str, settings: dict, day) -> dict:
    """The latest stored fit on or before day, as the run held it."""
    fits = _quietly(store.load_fits, output_dir, run_name, settings["series_symbol"], settings["first_fit_date"], day)
    if fits.empty:
        raise ValueError(f"{run_name} holds no fit on or before {day}")
    return fits.to_dict("records")[-1]


def _returns_table(data_dir, settings: dict, day) -> pd.DataFrame:
    """The returns of the stored close series from the first close through day; raise on any problem with the series."""
    closes = _quietly(returns.load_closes, data_dir, settings["series_symbol"], settings["series_name"],
                      settings["first_close"], day)
    problems = returns.series_problems(closes, settings["first_close"], day)
    if problems:
        raise ValueError(f"series {settings['series_symbol']}/{settings['series_name']}: " + "; ".join(problems))
    return returns.log_returns(closes)


def _check_state(state: dict, stored, label: str) -> None:
    """Raise naming every daily state value rebuilt here that differs from the stored one."""
    differ = [f"{column}: rebuilt {state[column]!r}, stored {stored[column]!r}" for column in simulate.DAILY_COLUMNS
              if not _same(state[column], stored[column])]
    if differ:
        raise ValueError(f"{label}: the rebuilt daily state differs from the stored one:\n  " + "\n  ".join(differ))


def _row_place(raw_day, valued, root: str, expiration: str, label: str) -> tuple:
    """(index of the row in raw_day, its place among the valued rows); raise unless it is one row with a value."""
    match = ((raw_day["root"] == root) & (raw_day["expiration"] == expiration)).to_numpy()
    if int(match.sum()) != 1:
        raise ValueError(f"{label}: {int(match.sum())} raw rows match, where one is needed")
    index = raw_day.index[match][0]
    if not bool(valued[index]):
        raise ValueError(f"{label}: the benchmark gives the row no value")
    return index, int(np.flatnonzero(raw_day.index[valued.to_numpy()] == index)[0])


def _grid_targets(day_targets: dict, place: int, strikes, spot: float) -> dict:
    """The row's own targets first, then ln(K / spot) for every strike K, all at the row's distance."""
    count = len(strikes)
    return {
        "distance": np.full(count + 1, int(day_targets["distance"][place])),
        "close_target": np.concatenate(([day_targets["close_target"][place]], np.log(strikes / spot))),
        "forward_target": np.concatenate(([day_targets["forward_target"][place]], np.full(count, np.nan))),
    }


def _check_close(rebuilt, stored, label: str) -> dict:
    """The rebuilt values of the close; raise naming each one that differs from the stored row in any digit."""
    values = {column: float(rebuilt[column]) for column in CHECKED_COLUMNS}
    differ = [f"{column}: rebuilt {values[column]!r}, stored {float(stored[column])!r}" for column in CHECKED_COLUMNS
              if not _same(values[column], float(stored[column]))]
    if differ:
        raise ValueError(f"{label}: the rebuilt values differ from the stored benchmark row:\n  " + "\n  ".join(differ))
    return values


def _style(case: dict, run_name: str) -> dict:
    """The style of the next benchmark added to the case; raise when it is there already or no style is left."""
    held = case.get("benchmarks", {})
    if run_name in held:
        raise ValueError(f"the case already holds the benchmark {run_name}")
    if len(held) >= len(compare.BENCHMARK_STYLES):
        raise ValueError(f"at most {len(compare.BENCHMARK_STYLES)} benchmark(s) have a style")
    return compare.BENCHMARK_STYLES[len(held)]


def _stored(output_dir, run_name: str, evaluation_name: str, source_run: str, roots: list, symbol: str, day,
            root: str, expiration: str, label: str) -> tuple:
    """(stored benchmark row, stored daily state row) of the expiry; raise unless there is exactly one of each."""
    stored_rows = _quietly(store.load_rows, output_dir, evaluation_name, source_run, run_name, roots, day, day)
    match = stored_rows[(stored_rows["root"] == root) & (stored_rows["expiration"] == expiration)]
    state = _quietly(store.load_daily, output_dir, run_name, symbol, day, day)
    if len(match) != 1 or len(state) != 1:
        raise ValueError(f"{label}: {len(match)} stored benchmark rows and {len(state)} stored daily states, where "
                         f"one of each is needed")
    return match.iloc[0], state.iloc[0]


def _date_task(data_dir, output_dir, run_name: str, settings: dict, raw_day, day, stored_state, label: str) -> dict:
    """The task the run built for the trade date: fit in force, returns through the date, every row's targets."""
    fit = _fit_in_force(output_dir, run_name, settings, day)
    if fit["fit_date"] != stored_state["fit_date"]:
        raise ValueError(f"{label}: the latest stored fit is of {fit['fit_date']}, the stored state used "
                         f"{stored_state['fit_date']}")
    table = _returns_table(data_dir, settings, day)
    checked = {"day_numbers": returns.day_numbers(table), "returns": table,
               "first_fit_date": trading_calendar.parse_date(settings["first_fit_date"])}
    return date_task(day, fit, checked, settings, raw_day)


def with_benchmark(data_dir, output_dir, run_name: str, evaluation_name: str, source_run: str, case: dict,
                   name: str) -> dict:
    """A copy of the density case with the benchmark's distribution and density of its row on the case's strike grid."""
    style = _style(case, run_name)
    day, root, expiration = trading_calendar.parse_date(case["asof_date"]), case["root"], case["expiration"]
    label = f"{run_name}: {root} trade date {day}, expiration {expiration}"
    roots = correction_store.raw_roots(output_dir, evaluation_name, source_run)
    settings = model_settings(output_dir, run_name, evaluation_name, source_run, roots)
    stored_row, stored_state = _stored(output_dir, run_name, evaluation_name, source_run, roots,
                                       settings["series_symbol"], day, root, expiration, label)
    raw_day = _quietly(evaluation_store.load_rows, output_dir, evaluation_name,
                       correction_store.raw_source_name(source_run), roots, day, day).reset_index(drop=True)
    task = _date_task(data_dir, output_dir, run_name, settings, raw_day, day, stored_state, label)
    state, shock_distribution = simulate.day_state(task)
    _check_state(state, stored_state, label)
    valued = rows.reasons(raw_day, trading_calendar.parse_date(settings["first_fit_date"])) == rows.VALUED
    index, place = _row_place(raw_day, valued, root, expiration, label)
    if int(task["targets"]["distance"][place]) != case["distance"]:
        raise ValueError(f"{label}: the row lies {task['targets']['distance'][place]} sessions away, not "
                         f"{case['distance']}")
    strikes = compare.strike_grid(case["slice"])
    targets = _grid_targets(task["targets"], place, strikes, float(raw_day.loc[index, "spot"]))
    values = simulate.path_values({**task, "targets": targets}, shock_distribution, state["next_variance"])
    # the row's values through the call the run made to store them
    row = raw_day.loc[[index]]
    rebuilt = rows.assemble(row, pd.Series(True, index=row.index),
                            {column: values[column][:1] for column in VALUE_NAMES},
                            correction_store.raw_position_clip(output_dir, evaluation_name, source_run, roots))
    at_close = _check_close(rebuilt.iloc[0], stored_row, label)
    distribution = values["u"][1:]
    if not (np.diff(distribution) >= 0).all():
        raise ValueError(f"{label}: the rebuilt distribution falls somewhere on the strike grid")
    points = density.quantiles(strikes, distribution, list(density.LEVELS.values()))
    entry = {
        "name": name, "style": style, "fit_date": stored_state["fit_date"],
        "persistence": float(stored_state["persistence"]),
        "volatility_percent": PERCENT * math.sqrt(stored_state["next_variance"]), "strikes": strikes,
        "distribution": distribution,
        # density per index point = density of the log return over the index level
        "density": values["density"][1:] / strikes,
        "points": dict(zip(density.LEVELS, (float(point) for point in points))), "at_close": at_close,
    }
    return {**case, "benchmarks": {**case.get("benchmarks", {}), run_name: entry}}
