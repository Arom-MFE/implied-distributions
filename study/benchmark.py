"""The benchmark's chance of ending at or below each level, trade date by trade date: its stored model run again with
the paths that made its stored rows, each date checked against the stored state and rows, the chances stored by date."""
import bisect
import itertools
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

import numpy as np
import pandas as pd

from correction import store as correction_store
from datapull import storage, trading_calendar
from evaluation import store as evaluation_store
from garch import returns, simulate
from garch import rows as benchmark_rows
from garch import store as garch_store
from garch.case import model_settings
from garch.run import date_task
from study.chances import KEY_COLUMNS, chance_column, level_strikes

# the stored benchmark values a rebuilt trade date must equal in every digit
CHECKED_COLUMNS = ["u", "z", "log_density", "q_forward", "q_spot"]
VALUE_NAMES = ("u", "density", "q_forward", "q_spot")
ROW_COLUMNS = ["root", "asof_date", "expiration", "sessions_to_expiry"]
# tasks handed to the pool ahead of the results, per worker, so memory stays small
TASKS_IN_FLIGHT_PER_WORKER = 2
PROGRESS_EVERY_DATES = 50
SECONDS_PER_MINUTE = 60


def chances_name(source_run: str, benchmark: str) -> str:
    """The name the benchmark's chances are stored under: the benchmark's own folder name."""
    return correction_store.source_name(source_run, benchmark)


def study_folder(output_dir, evaluation_name: str, source_run: str, study_name: str) -> Path:
    """<output_dir>/evaluation/<evaluation_name>/<source_run>_<study_name>."""
    return evaluation_store.source_folder(output_dir, evaluation_name,
                                          correction_store.source_name(source_run, study_name))


def _place(roots: list, source_run: str, benchmark: str) -> tuple:
    """(asset, symbol, name) of the benchmark's chances inside the study folder."""
    return evaluation_store.ASSET, evaluation_store.roots_folder(roots), chances_name(source_run, benchmark)


def ensure_spec(folder, roots: list, source_run: str, benchmark: str, spec: dict) -> None:
    """Save the spec of the benchmark's chances on first use; raise if the stored one differs."""
    storage.ensure_spec(folder, *_place(roots, source_run, benchmark), spec)


def has_chances(folder, roots: list, source_run: str, benchmark: str, day) -> bool:
    """True when the chances of the trade date are stored."""
    return storage.has(folder, *_place(roots, source_run, benchmark), day)


def write_chances(folder, roots: list, source_run: str, benchmark: str, day, frame, overwrite: bool) -> None:
    """Write the chances of one trade date."""
    storage.write(folder, frame, *_place(roots, source_run, benchmark), day, overwrite=overwrite)


def load_chances(folder, roots: list, source_run: str, benchmark: str, start, end) -> pd.DataFrame:
    """Stored chances from start to end, in date order."""
    return storage.load(folder, *_place(roots, source_run, benchmark), start, end)


def check_keys(rows, table, label: str) -> None:
    """Raise unless table holds the keys of rows in the same order."""
    if len(table) != len(rows):
        raise ValueError(f"{label} holds {len(table)} rows and the rows {len(rows)}; they must hold the same keys")
    for column in KEY_COLUMNS:
        differ = table[column].to_numpy() != rows[column].to_numpy()
        if differ.any():
            raise ValueError(f"{label} and the rows differ in {column} on {int(differ.sum())} rows")


def model_inputs(data_dir, output_dir, evaluation_name: str, source_run: str, benchmark: str, roots: list,
                 history_end) -> dict:
    """What every trade date of the benchmark needs, read once: settings, stored fits, returns, position clip."""
    settings = model_settings(output_dir, benchmark, evaluation_name, source_run, roots)
    fits = garch_store.load_fits(output_dir, benchmark, settings["series_symbol"], settings["first_fit_date"],
                                 history_end)
    if fits.empty:
        raise ValueError(f"{benchmark} holds no stored fit from {settings['first_fit_date']} to {history_end}")
    closes = returns.load_closes(data_dir, settings["series_symbol"], settings["series_name"], settings["first_close"],
                                 history_end)
    problems = returns.series_problems(closes, settings["first_close"], history_end)
    if problems:
        raise ValueError(f"series {settings['series_symbol']}/{settings['series_name']}: " + "; ".join(problems))
    table = returns.log_returns(closes)
    first_fit_date = trading_calendar.parse_date(settings["first_fit_date"])
    records = fits.to_dict("records")
    return {
        "settings": settings, "fits": records, "fit_dates": [fit["fit_date"] for fit in records],
        "checked": {"day_numbers": returns.day_numbers(table), "returns": table, "first_fit_date": first_fit_date},
        "clip": correction_store.raw_position_clip(output_dir, evaluation_name, source_run, roots),
    }


def valued_rows(raw_day, inputs: dict) -> pd.Series:
    """True on the raw rows the benchmark gives a value."""
    return benchmark_rows.reasons(raw_day, inputs["checked"]["first_fit_date"]) == benchmark_rows.VALUED


def level_targets(own: dict, raw_day, valued, levels) -> tuple:
    """(targets, with_strikes): the valued rows' own targets, then per level one ln(strike / spot) at the row's
    distance for each valued row whose level strikes are all finite and positive."""
    chosen = raw_day[valued]
    strikes = level_strikes(chosen, levels).to_numpy(dtype=float)
    with_strikes = (np.isfinite(strikes) & (strikes > 0)).all(axis=1)
    spot = chosen["spot"].to_numpy(dtype=float)[with_strikes]
    distance = own["distance"][with_strikes]
    added = [np.log(strikes[with_strikes, column] / spot) for column in range(len(levels))]
    targets = {
        "distance": np.concatenate([own["distance"], *[distance] * len(levels)]),
        "close_target": np.concatenate([own["close_target"], *added]),
        "forward_target": np.concatenate([own["forward_target"], np.full(len(spot) * len(levels), np.nan)]),
    }
    return targets, with_strikes


def day_task(day, raw_day, inputs: dict, levels) -> dict:
    """The task the benchmark run built for the date with the level targets added; its valued rows and their strikes."""
    valued = valued_rows(raw_day, inputs)
    if not valued.any():
        raise ValueError(f"trade date {day} has no valued row, so it needs no paths")
    index = bisect.bisect_right(inputs["fit_dates"], day)
    if not index:
        raise ValueError(f"trade date {day} has valued rows and no stored fit on or before it")
    task = date_task(day, inputs["fits"][index - 1], inputs["checked"], inputs["settings"], raw_day)
    # the paths depend only on the date and the longest distance, which the level targets do not change
    targets, with_strikes = level_targets(task["targets"], raw_day, valued, levels)
    return {"task": {**task, "targets": targets}, "valued": valued, "with_strikes": with_strikes}


def date_work(task: dict) -> dict:
    """The daily state and the values of every target of one trade date; runs in a worker process."""
    state, distribution = simulate.day_state(task)
    return {"state": state, "values": simulate.path_values(task, distribution, state["next_variance"])}


def each_result(function, tasks, workers: int):
    """Yield (key, function(task)) over (key, task) pairs: in this process for one worker, else in a process pool."""
    if workers == 1:
        for key, task in tasks:
            yield key, function(task)
        return
    tasks = iter(tasks)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        pending = {pool.submit(function, task): key
                   for key, task in itertools.islice(tasks, TASKS_IN_FLIGHT_PER_WORKER * workers)}
        while pending:
            done, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                key = pending.pop(future)
                yield key, future.result()
                for next_key, next_task in itertools.islice(tasks, 1):
                    pending[pool.submit(function, next_task)] = next_key


def _same(first, second) -> bool:
    """True when two values are equal, or both missing."""
    if pd.isna(first) and pd.isna(second):
        return True
    return first == second


def check_state(state: dict, stored, day) -> None:
    """Raise naming every daily state value rebuilt here that differs from the stored one."""
    differ = [f"{column}: rebuilt {state[column]!r}, stored {stored[column]!r}" for column in simulate.DAILY_COLUMNS
              if not _same(state[column], stored[column])]
    if differ:
        raise ValueError(f"trade date {day}: the rebuilt daily state differs from the stored one:\n  "
                         + "\n  ".join(differ))


def check_rows(raw_day, valued, values: dict, clip: float, stored, day) -> None:
    """Raise unless the date's own values, assembled as the run assembled them, equal the stored rows in every digit."""
    count = int(valued.sum())
    table = benchmark_rows.assemble(raw_day, valued, {name: values[name][:count] for name in VALUE_NAMES}, clip)
    check_keys(table, stored, f"the stored benchmark rows of {day}")
    differ = [column for column in CHECKED_COLUMNS
              if not np.array_equal(table[column].to_numpy(dtype=float), stored[column].to_numpy(dtype=float),
                                    equal_nan=True)]
    if differ:
        raise ValueError(f"trade date {day}: rebuilt {', '.join(differ)} differ from the stored benchmark rows")


def _chance_frame(raw_day, levels, values) -> pd.DataFrame:
    """ROW_COLUMNS of the raw rows in raw order, then one chance column per level from values (rows by levels)."""
    frame = raw_day[ROW_COLUMNS].reset_index(drop=True)
    for place, level in enumerate(levels):
        frame[chance_column(level)] = values[:, place]
    return frame


def missing_chances(raw_day, levels) -> pd.DataFrame:
    """The chance frame of a date the benchmark values no row of."""
    return _chance_frame(raw_day, levels, np.full((len(raw_day), len(levels)), np.nan))


def date_chances(raw_day, valued, with_strikes, values: dict, levels) -> pd.DataFrame:
    """The chance frame of a computed date: the u of each level target; missing on rows without one."""
    count, per_level = int(valued.sum()), int(with_strikes.sum())
    if len(values["u"]) != count + per_level * len(levels):
        raise ValueError(f"{len(values['u'])} values for {count} own and {per_level * len(levels)} level targets")
    at = np.flatnonzero(valued.to_numpy())[with_strikes]
    out = np.full((len(raw_day), len(levels)), np.nan)
    for place in range(len(levels)):
        start = count + place * per_level
        out[at, place] = values["u"][start:start + per_level]
    return _chance_frame(raw_day, levels, out)


def stored_for_checks(output_dir, evaluation_name: str, source_run: str, benchmark: str, roots: list, symbol: str,
                      start, end) -> dict:
    """The stored daily states and benchmark rows from start to end, each as {trade date: state row or rows}."""
    states = garch_store.load_daily(output_dir, benchmark, symbol, start, end)
    stored_rows = correction_store.load_rows(output_dir, evaluation_name, source_run, benchmark, roots, start, end,
                                             columns=[*KEY_COLUMNS, *CHECKED_COLUMNS])
    return {
        "states": {day: frame.iloc[0] for day, frame in states.groupby("asof_date", sort=True)},
        "rows": {day: frame.reset_index(drop=True) for day, frame in stored_rows.groupby("asof_date", sort=True)},
    }


def computed_dates(days: list, raw_by_date: dict, inputs: dict, levels, stored: dict, workers: int):
    """Yield (trade date, chance frame) of each date, computed in workers and checked here against the stored date."""
    held = {}

    def tasks():
        for day in days:
            held[day] = day_task(day, raw_by_date[day], inputs, levels)
            yield day, held[day]["task"]

    for day, result in each_result(date_work, tasks(), workers):
        prepared, raw_day = held.pop(day), raw_by_date[day]
        if day not in stored["states"] or day not in stored["rows"]:
            raise ValueError(f"trade date {day}: no stored daily state or benchmark rows to check against")
        check_state(result["state"], stored["states"][day], day)
        check_rows(raw_day, prepared["valued"], result["values"], inputs["clip"], stored["rows"][day], day)
        yield day, date_chances(raw_day, prepared["valued"], prepared["with_strikes"], result["values"], levels)


def _progress(done: int, total: int, started: float) -> None:
    """Dates done, seconds per date and time left."""
    seconds = (time.perf_counter() - started) / done
    print(f"dates {done}/{total}: {seconds:.2f} s per date, about {seconds * (total - done) / SECONDS_PER_MINUTE:.1f} "
          f"min left")


def run_dates(data_dir, output_dir, evaluation_name: str, source_run: str, study_name: str, benchmark: str,
              roots: list, levels, history: tuple, workers: int, overwrite: bool) -> dict:
    """Compute, check and store the chances of every trade date of history that holds raw rows and is not stored."""
    started = time.perf_counter()
    folder = study_folder(output_dir, evaluation_name, source_run, study_name)
    sessions = [session.date for session in trading_calendar.sessions_between(*history)]
    with_rows = [day for day in sessions
                 if garch_store.has_raw_rows(output_dir, evaluation_name, source_run, roots, day)]
    left = [day for day in with_rows if overwrite or not has_chances(folder, roots, source_run, benchmark, day)]
    print(f"{benchmark} chances: {len(sessions)} sessions, {len(with_rows)} with raw rows, "
          f"{len(with_rows) - len(left)} stored already, {len(left)} left")
    counts = {"stored already": len(with_rows) - len(left), "without valued row": 0, "computed": 0,
              "valued rows without level strikes": 0}
    if not left:
        return counts
    inputs = model_inputs(data_dir, output_dir, evaluation_name, source_run, benchmark, roots, history[1])
    raw_rows = evaluation_store.load_rows(output_dir, evaluation_name, correction_store.raw_source_name(source_run),
                                          roots, left[0], left[-1])
    wanted = set(left)
    raw_by_date = {day: frame.reset_index(drop=True) for day, frame in raw_rows.groupby("asof_date", sort=True)
                   if day in wanted}
    compute = [day for day in left if valued_rows(raw_by_date[day], inputs).any()]
    for day in sorted(wanted - set(compute)):
        write_chances(folder, roots, source_run, benchmark, day, missing_chances(raw_by_date[day], levels), overwrite)
    counts["without valued row"] = len(left) - len(compute)
    print(f"{counts['without valued row']} date(s) with no valued row written with missing chances; "
          f"{len(compute)} to compute with {workers} worker(s)")
    if compute:
        stored = stored_for_checks(output_dir, evaluation_name, source_run, benchmark, roots,
                                   inputs["settings"]["series_symbol"], compute[0], compute[-1])
        compute_started = time.perf_counter()
        for day, frame in computed_dates(compute, raw_by_date, inputs, levels, stored, workers):
            write_chances(folder, roots, source_run, benchmark, day, frame, overwrite)
            unpriced = (valued_rows(raw_by_date[day], inputs).to_numpy()
                        & frame[chance_column(levels[0])].isna().to_numpy())
            counts["valued rows without level strikes"] += int(unpriced.sum())
            counts["computed"] += 1
            if counts["computed"] % PROGRESS_EVERY_DATES == 0 or counts["computed"] == len(compute):
                _progress(counts["computed"], len(compute), compute_started)
    print(f"{benchmark} chances: {counts['computed']} date(s) computed and checked against the stored state and rows; "
          f"{counts['valued rows without level strikes']} valued row(s) without level strikes keep missing chances; "
          f"wall time {time.perf_counter() - started:.1f} s")
    return counts
