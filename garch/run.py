"""Fit the GJR-GARCH(1,1) once per fit date, value the raw rows of each trade date by filtered historical simulation,
store the model state and the benchmark rows, and score each block against the raw density and stored corrections."""
import bisect
import itertools
import math
import numbers
import re
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait

import pandas as pd

from correction import scoring, training
from correction import store as correction_store
from datapull import show_inventory, trading_calendar
from evaluation import rows as evaluation_rows
from evaluation import store as evaluation_store
from evaluation.sample import DATE_PATTERN
from garch import fit, returns, rows, score, shocks, simulate, store

SETTING_KEYS = ("series_symbol", "series_name", "first_close", "window_sessions", "refit", "first_fit_date", "shocks",
                "paths", "seed", "density_grid_step")
# tasks handed to the pool ahead of the results, per worker, so memory stays small
TASKS_IN_FLIGHT_PER_WORKER = 2
PROGRESS_EVERY_DATES = 50
# Yahoo close against a row's spot: dates further apart than this, in index points, are listed
SPOT_TOLERANCE = 0.01
SECONDS_PER_MINUTE = 60
LISTED_BLOCK_DATES = 10


def _is_int(value) -> bool:
    """True for an int that is not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def _date_text_problem(label: str, value) -> list:
    """A problem when value is not a real date written as YYYY-MM-DD."""
    if not isinstance(value, str) or not re.fullmatch(DATE_PATTERN, value):
        return [f"{label} must be 'YYYY-MM-DD' text, got {value!r}"]
    try:
        trading_calendar.parse_date(value)
    except ValueError as error:
        return [f"{label} {value!r}: {error}"]
    return []


def _first_fit_date_problems(value) -> list:
    """Problems with first_fit_date: not date text, outside the calendar, or not an NYSE session."""
    problems = _date_text_problem("first_fit_date", value)
    if problems:
        return problems
    try:
        is_session = trading_calendar.session_on(value) is not None
    except ValueError as error:
        return [f"first_fit_date {value!r}: {error}"]
    return [] if is_session else [f"first_fit_date {value} is not an NYSE session"]


def _has_setting_keys(settings) -> bool:
    """True when settings is a dict with exactly the model setting keys."""
    return isinstance(settings, dict) and set(settings) == set(SETTING_KEYS)


def _series_setting_problems(settings: dict) -> list:
    """Problems with the settings that name the series and its first close."""
    problems = []
    for key in ("series_symbol", "series_name"):
        if not isinstance(settings[key], str) or not re.fullmatch(r"[A-Za-z0-9_]+", settings[key]):
            problems.append(f"{key} must be letters, digits and underscores, got {settings[key]!r}")
    return problems + _date_text_problem("first_close", settings["first_close"])


def _settings_problems(settings) -> list:
    """Problems with the model settings: the keys, then each value."""
    if not _has_setting_keys(settings):
        return [f"settings must be a dict with exactly the keys {list(SETTING_KEYS)}, got {settings!r}"]
    problems = _series_setting_problems(settings)
    window = settings["window_sessions"]
    if window is not None and not (_is_int(window) and window >= 1):
        problems.append(f"window_sessions must be None or an int of at least 1, got {window!r}")
    if settings["refit"] not in training.REFITS:
        problems.append(f"refit must be one of {list(training.REFITS)}, got {settings['refit']!r}")
    first_fit_problems = _first_fit_date_problems(settings["first_fit_date"])
    problems += first_fit_problems
    if not problems and settings["first_close"] >= settings["first_fit_date"]:
        problems.append(f"first_close {settings['first_close']} is not before first_fit_date "
                        f"{settings['first_fit_date']}")
    if settings["shocks"] not in shocks.KINDS:
        problems.append(f"shocks must be one of {list(shocks.KINDS)}, got {settings['shocks']!r}")
    if not (_is_int(settings["paths"]) and settings["paths"] >= 1):
        problems.append(f"paths must be an int of at least 1, got {settings['paths']!r}")
    if not (_is_int(settings["seed"]) and settings["seed"] >= 0):
        problems.append(f"seed must be an int of at least 0, got {settings['seed']!r}")
    step = settings["density_grid_step"]
    if isinstance(step, bool) or not isinstance(step, numbers.Real) or not (math.isfinite(step) and step > 0):
        problems.append(f"density_grid_step must be a finite number above 0, got {step!r}")
    return problems


def _names_ok(evaluation_name, source_run, run_name) -> bool:
    """True when the three names are lowercase letters, digits and underscores."""
    return all(isinstance(value, str) and re.fullmatch(evaluation_store.NAME_PATTERN, value)
               for value in (evaluation_name, source_run, run_name))


def _name_problems(output_dir, evaluation_name, source_run, run_name) -> list:
    """Problems with the names, and a benchmark folder that is a raw source's or a correction's."""
    problems = []
    for label, value in (("evaluation_name", evaluation_name), ("source_run", source_run), ("run_name", run_name)):
        if not isinstance(value, str) or not re.fullmatch(evaluation_store.NAME_PATTERN, value):
            problems.append(f"{label} must be lowercase letters, digits and underscores, got {value!r}")
    if problems:
        return problems
    folder_name = store.benchmark_name(source_run, run_name)
    if folder_name in [evaluation_store.source_name(source_run, source) for source in evaluation_rows.SOURCES]:
        problems.append(f"benchmark folder {folder_name} is the folder of a raw source; choose another run_name")
    elif (correction_store.holds_curves(output_dir, evaluation_name, source_run, run_name)
          or correction_store.holds_state_or_fits(output_dir, evaluation_name, source_run, run_name)):
        problems.append(f"benchmark folder {folder_name} holds a correction; choose another run_name")
    return problems


def _compare_problems(output_dir, evaluation_name, source_run, run_name, roots, compare_with) -> list:
    """Problems with compare_with: not a list of names, this run, a raw source, a repeat, no stored rows."""
    if not isinstance(compare_with, list):
        return [f"compare_with must be a list of correction names, got {compare_with!r}"]
    problems = []
    raw_names = [evaluation_store.source_name(source_run, source) for source in evaluation_rows.SOURCES]
    for name in compare_with:
        if not isinstance(name, str) or not re.fullmatch(evaluation_store.NAME_PATTERN, name):
            problems.append(f"compare_with: {name!r} is not a name of lowercase letters, digits and underscores")
        elif name == run_name:
            problems.append(f"compare_with names this run, {name}")
        elif _names_ok(evaluation_name, source_run, run_name) and correction_store.source_name(source_run, name) in raw_names:
            problems.append(f"compare_with: {correction_store.source_name(source_run, name)} is a raw source")
        # roots is empty when the raw rows could not be read; that problem is listed on its own
        elif roots and not correction_store.has_rows(output_dir, evaluation_name, source_run, name, roots):
            problems.append(f"compare_with: {name} has no stored corrected rows for "
                            f"{evaluation_store.roots_folder(roots)} under evaluation {evaluation_name}")
    repeated = sorted({repr(name) for name in compare_with if compare_with.count(name) > 1})
    if repeated:
        problems.append(f"compare_with names {', '.join(repeated)} more than once")
    return problems


def _behaviour_problems(workers, overwrite, figures) -> list:
    """Problems with workers, overwrite and figures."""
    problems = []
    if not (_is_int(workers) and workers >= 1):
        problems.append(f"workers must be an int of at least 1, got {workers!r}")
    for label, value in (("overwrite", overwrite), ("figures", figures)):
        if not isinstance(value, bool):
            problems.append(f"{label} must be True or False, got {value!r}")
    return problems


def _blocks_outside_history(output_dir, evaluation_name, source_run, run_name, roots, blocks, history) -> list:
    """Problems: block dates outside the history range that have raw rows and no stored benchmark rows."""
    problems = []
    for block in blocks:
        sessions = trading_calendar.sessions_between(*block)
        outside = [session.date for session in sessions if not history[0] <= session.date <= history[1]]
        missing = [day for day in outside if store.has_raw_rows(output_dir, evaluation_name, source_run, roots, day)
                   and not store.has_rows(output_dir, evaluation_name, source_run, run_name, roots, day)]
        if missing:
            listed = ", ".join(day.isoformat() for day in missing[:LISTED_BLOCK_DATES])
            problems.append(f"block {block!r}: {len(missing)} trade date(s) outside the history range have raw rows "
                            f"and no stored benchmark rows ({listed}); widen HISTORY_START and HISTORY_END")
    return problems


def _fit_dates_in_force(settings: dict, history_start, history_end) -> list:
    """Fit dates from first_fit_date on: the latest on or before history_start and every later one up to history_end."""
    first = trading_calendar.parse_date(settings["first_fit_date"])
    if first > trading_calendar.parse_date(history_end):
        return []
    # the fit dates do not depend on history_start, so a run over part of the range fits the same dates
    dates = training.fit_dates(settings["first_fit_date"], history_end, settings["refit"], settings["first_fit_date"])
    start = trading_calendar.parse_date(history_start)
    earlier = [day for day in dates if day <= start]
    return earlier[-1:] + [day for day in dates if day > start]


def _series_checked(data_dir, settings, history_end, problems: list):
    """The returns table and its day numbers, or (None, None) after adding the series' problems to problems."""
    try:
        closes = returns.load_closes(data_dir, settings["series_symbol"], settings["series_name"],
                                     settings["first_close"], history_end)
    except FileNotFoundError as error:
        problems.append(str(error))
        return None, None
    series_problems = returns.series_problems(closes, settings["first_close"], history_end)
    if series_problems:
        problems += [f"series {settings['series_symbol']}/{settings['series_name']}: {problem}"
                     for problem in series_problems]
        return None, None
    table = returns.log_returns(closes)
    return table, returns.day_numbers(table)


def _check_inputs(data_dir, output_dir, run_name, evaluation_name, source_run, history_start, history_end, blocks,
                  compare_with, settings, workers, overwrite, figures) -> dict:
    """Raise one ValueError listing every problem; returns what the run needs, read once."""
    name_problems = _name_problems(output_dir, evaluation_name, source_run, run_name)
    problems = list(name_problems)
    settings_problems = _settings_problems(settings)
    problems += settings_problems
    problems += _behaviour_problems(workers, overwrite, figures)
    sessions, history = [], None
    for label, value in (("history_start", history_start), ("history_end", history_end)):
        problems += _date_text_problem(label, value)
    try:
        sessions = trading_calendar.sessions_between(history_start, history_end)
    except (ValueError, TypeError) as error:
        problems.append(f"HISTORY_START and HISTORY_END: {error}")
    else:
        if not sessions:
            problems.append(f"no NYSE session from HISTORY_START {history_start} to HISTORY_END {history_end}")
        history = (trading_calendar.parse_date(history_start), trading_calendar.parse_date(history_end))
    block_problems = []
    if not isinstance(blocks, list):
        block_problems = [f"blocks must be a list of (start, end) pairs, got {blocks!r}"]
    elif blocks:
        block_problems = scoring.block_problems(blocks, None)
    problems += block_problems
    roots, position_clip, block_settings = [], None, []
    if not name_problems:
        try:
            roots = correction_store.raw_roots(output_dir, evaluation_name, source_run)
            position_clip = correction_store.raw_position_clip(output_dir, evaluation_name, source_run, roots)
        except ValueError as error:
            problems.append(str(error))
            roots = []
        if roots and isinstance(blocks, list) and blocks and not block_problems:
            block_settings, missing_blocks = scoring.raw_block_settings(output_dir, evaluation_name, source_run, blocks)
            problems += missing_blocks
            if history is not None:
                problems += _blocks_outside_history(output_dir, evaluation_name, source_run, run_name, roots, blocks,
                                                    history)
    problems += _compare_problems(output_dir, evaluation_name, source_run, run_name, roots, compare_with)
    fit_dates, windows, table, day_numbers = [], {}, None, None
    if not settings_problems and history is not None:
        others = store.other_symbols(output_dir, run_name, settings["series_symbol"]) if not name_problems else []
        if others:
            problems.append(f"model folder {store.model_folder(output_dir, run_name)} holds symbol(s) {others}; "
                            f"one run name holds one series")
        if roots and position_clip is not None:
            problems += store.spec_problems(output_dir, run_name, settings["series_symbol"], evaluation_name,
                                            source_run, roots, settings, position_clip)
        fit_dates = _fit_dates_in_force(settings, history_start, history_end)
    # the series is checked whenever its own settings and the history range can be read
    if _has_setting_keys(settings) and not _series_setting_problems(settings) and history is not None:
        table, day_numbers = _series_checked(data_dir, settings, history_end, problems)
        if table is not None and not settings_problems:
            for day in fit_dates:
                try:
                    windows[day] = returns.fit_window(day_numbers, day, settings["window_sessions"])
                except ValueError as error:
                    problems.append(str(error))
    if problems:
        raise ValueError("garch settings have problems:\n  " + "\n  ".join(problems))
    return {"roots": roots, "position_clip": position_clip, "sessions": [session.date for session in sessions],
            "history": history, "fit_dates": fit_dates, "windows": windows, "returns": table,
            "day_numbers": day_numbers, "block_settings": block_settings}


def _each_result(function, tasks, workers: int):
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


def _spot_check(raw_rows, table) -> None:
    """Print the largest gap between the Yahoo close and the rows' spot over the trade dates, and each date above tolerance."""
    yahoo = dict(zip(table["asof_date"], table["close"]))
    gaps = (raw_rows["spot"] - raw_rows["asof_date"].map(yahoo)).abs().groupby(raw_rows["asof_date"]).max().dropna()
    if gaps.empty:
        print("Yahoo close against spot: no trade date with a spot")
        return
    print(f"Yahoo close against spot over {len(gaps)} trade date(s): largest gap {gaps.max():.4f} index points on "
          f"{gaps.idxmax()}")
    above = gaps[gaps > SPOT_TOLERANCE]
    print(f"trade dates with a gap above {SPOT_TOLERANCE}: "
          + (", ".join(f"{day} ({gap:.4f})" for day, gap in above.items()) if not above.empty else "none"))


def _fit_task(day, window: tuple, table, settings: dict) -> dict:
    """What one fit needs: its window's returns and dates."""
    first, stop = window
    return {"fit_date": day, "first_return_date": table["asof_date"].iloc[first],
            "last_return_date": table["asof_date"].iloc[stop - 1],
            "window_returns": table["log_return"].to_numpy()[first:stop], "shocks": settings["shocks"]}


def _stored_fit_problems(stored: dict, task: dict) -> list:
    """Differences between a stored fit's window and the window the settings give."""
    window = task["window_returns"]
    expected = {"first_return_date": task["first_return_date"], "last_return_date": task["last_return_date"],
                "returns": len(window), "start_variance": float(window.var())}
    return [f"stored fit {task['fit_date']}: {key} {stored[key]!r}, expected {value!r}"
            for key, value in expected.items() if stored[key] != value]


def _fits(output_dir, run_name: str, settings: dict, checked: dict, workers: int, overwrite: bool) -> dict:
    """Every fit in force, read when stored and made otherwise; all of them before any path is simulated."""
    symbol, dates = settings["series_symbol"], checked["fit_dates"]
    tasks = {day: _fit_task(day, checked["windows"][day], checked["returns"], settings) for day in dates}
    stored = {}
    if not overwrite and any(store.has_fit(output_dir, run_name, symbol, day) for day in dates):
        found = store.load_fits(output_dir, run_name, symbol, dates[0], dates[-1]).to_dict("records")
        stored = {row["fit_date"]: row for row in found if row["fit_date"] in tasks}
    problems = [problem for day, row in stored.items() for problem in _stored_fit_problems(row, tasks[day])]
    if problems:
        raise ValueError("stored fits were made on other windows:\n  " + "\n  ".join(problems))
    started = time.perf_counter()
    made = {}
    for day, row in _each_result(fit.fit_row, [(day, task) for day, task in tasks.items() if day not in stored],
                                 workers):
        store.write_fit(output_dir, run_name, symbol, row, overwrite)
        made[day] = row
    print(f"fits: {len(dates)} in force ({settings['refit']}), {len(stored)} read, {len(made)} made in "
          f"{time.perf_counter() - started:.1f} s")
    fits = {day: stored.get(day, made.get(day)) for day in dates}
    for day in sorted({dates[0], dates[-1]}):
        row = fits[day]
        print(f"fit {day}: mu {row['mu']:.3e}, omega {row['omega']:.3e}, alpha {row['alpha']:.4f}, "
              f"gamma {row['gamma']:.4f}, beta {row['beta']:.4f}, persistence {row['persistence']:.4f}")
    return fits


def _model_settings(settings: dict) -> dict:
    """The settings a date's paths need."""
    return {key: settings[key] for key in ("shocks", "paths", "seed", "density_grid_step")}


def date_task(day, fit_row: dict, checked: dict, settings: dict, raw_day) -> dict:
    """What one trade date needs: the fit, the returns from the fit window's first through the date, the targets."""
    numbers, table = checked["day_numbers"], checked["returns"]
    first = returns.count_before(numbers, fit_row["first_return_date"])
    stop = returns.count_through(numbers, day)
    rows.check_no_look_ahead(day, fit_row, table["asof_date"].iloc[stop - 1])
    valued = None if raw_day is None else (rows.reasons(raw_day, checked["first_fit_date"]) == rows.VALUED)
    return {
        "trade_date": day, "fit": fit_row, "returns": table["log_return"].to_numpy()[first:stop],
        "close": float(table["close"].iloc[stop - 1]), "settings": _model_settings(settings),
        "targets": None if raw_day is None else rows.targets(raw_day, valued),
    }


def _plan(output_dir, run_name, evaluation_name, source_run, settings, checked, raw_by_date, fits, overwrite) -> tuple:
    """(dates to compute with their fit date, dates whose rows get no value, counts of dates skipped by reason)."""
    symbol, roots, fit_list = settings["series_symbol"], checked["roots"], list(fits)
    compute, unvalued, skipped = [], [], {"rows stored": 0, "state stored, no rows": 0, "no fit, no rows": 0}
    for day in checked["sessions"]:
        index = bisect.bisect_right(fit_list, day)
        fit_date = fit_list[index - 1] if index else None
        if day in raw_by_date:
            if not overwrite and store.has_rows(output_dir, evaluation_name, source_run, run_name, roots, day):
                skipped["rows stored"] += 1
            elif fit_date is None:
                unvalued.append(day)
            else:
                compute.append((day, fit_date))
        elif fit_date is None:
            skipped["no fit, no rows"] += 1
        elif not overwrite and store.has_daily(output_dir, run_name, symbol, day):
            skipped["state stored, no rows"] += 1
        else:
            compute.append((day, fit_date))
    return compute, unvalued, skipped


def _keep_state(output_dir, run_name: str, symbol: str, state, overwrite: bool) -> None:
    """Write the state, or check that the stored one is the same and keep it."""
    day = state["asof_date"].iloc[0]
    if overwrite or not store.has_daily(output_dir, run_name, symbol, day):
        store.write_daily(output_dir, run_name, symbol, state, overwrite)
        return
    stored = store.load_daily(output_dir, run_name, symbol, day, day)
    if not stored.equals(state):
        raise ValueError(f"the stored daily state of {day} differs from the one computed now; "
                         f"use OVERWRITE or a new RUN_NAME")


def _progress(done: int, total: int, started: float) -> None:
    """Dates done, seconds per date and time left."""
    seconds = (time.perf_counter() - started) / done
    print(f"dates {done}/{total}: {seconds:.2f} s per date, about {seconds * (total - done) / SECONDS_PER_MINUTE:.1f} "
          f"min left")


def _dates(output_dir, run_name, evaluation_name, source_run, settings, checked, raw_by_date, fits, workers,
           overwrite) -> dict:
    """Compute every trade date not yet stored: state first, rows last, written by this process only."""
    symbol, roots, clip = settings["series_symbol"], checked["roots"], checked["position_clip"]
    compute, unvalued, skipped = _plan(output_dir, run_name, evaluation_name, source_run, settings, checked,
                                       raw_by_date, fits, overwrite)
    print(f"trade dates: {len(checked['sessions'])} sessions; {len(compute)} to compute, {len(unvalued)} with rows "
          f"and no fit in force; skipped " + ", ".join(f"{label} {count}" for label, count in skipped.items()))
    for day in unvalued:
        raw_day = raw_by_date[day]
        valued = pd.Series(False, index=raw_day.index)
        empty = {name: [] for name in ("u", "density", "q_forward", "q_spot")}
        table = rows.assemble(raw_day, valued, empty, clip)
        rows.check_table(raw_day, table, valued, day)
        store.write_rows(output_dir, evaluation_name, source_run, run_name, roots, day, table, overwrite)
    tasks = ((day, date_task(day, fits[fit_date], checked, settings, raw_by_date.get(day)))
             for day, fit_date in compute)
    started, done = time.perf_counter(), 0
    for day, result in _each_result(simulate.date_result, tasks, workers):
        _keep_state(output_dir, run_name, symbol, pd.DataFrame([result["state"]], columns=simulate.DAILY_COLUMNS),
                    overwrite)
        if day in raw_by_date:
            raw_day = raw_by_date[day]
            valued = rows.reasons(raw_day, checked["first_fit_date"]) == rows.VALUED
            table = rows.assemble(raw_day, valued, result["values"], clip)
            rows.check_table(raw_day, table, valued, day)
            store.write_rows(output_dir, evaluation_name, source_run, run_name, roots, day, table, overwrite)
        done += 1
        if done % PROGRESS_EVERY_DATES == 0 or done == len(compute):
            _progress(done, len(compute), started)
    return {"computed": len(compute), "without fit": len(unvalued), **skipped}


def run(data_dir, output_dir, run_name: str, evaluation_name: str, source_run: str, history_start, history_end,
        blocks: list, compare_with: list, settings: dict, workers: int, overwrite: bool, figures: bool) -> dict:
    """Fit, simulate and store every trade date of the history range, then score each block; returns the counts."""
    started = time.perf_counter()
    checked = _check_inputs(data_dir, output_dir, run_name, evaluation_name, source_run, history_start, history_end,
                            blocks, compare_with, settings, workers, overwrite, figures)
    checked["first_fit_date"] = trading_calendar.parse_date(settings["first_fit_date"])
    roots, clip, symbol = checked["roots"], checked["position_clip"], settings["series_symbol"]
    raw_name = correction_store.raw_source_name(source_run)
    store.ensure_specs(output_dir, run_name, symbol, evaluation_name, source_run, roots, settings, clip)
    print(f"garch {run_name}: series {symbol}/{settings['series_name']}, evaluation {evaluation_name}, raw source "
          f"{raw_name}, roots {', '.join(roots)}; trade dates {history_start} to {history_end}; {workers} worker(s)")
    raw_rows = evaluation_store.load_rows(output_dir, evaluation_name, raw_name, roots, history_start, history_end)
    _spot_check(raw_rows, checked["returns"])
    counts = rows.reasons(raw_rows, checked["first_fit_date"]).value_counts()
    print("rows by reason: " + ", ".join(f"{reason} {int(counts.get(reason, 0))}" for reason in rows.REASONS))
    raw_by_date = {day: frame.reset_index(drop=True) for day, frame in raw_rows.groupby("asof_date", sort=True)}
    fits = _fits(output_dir, run_name, settings, checked, workers, overwrite) if checked["fit_dates"] else {}
    date_counts = _dates(output_dir, run_name, evaluation_name, source_run, settings, checked, raw_by_date, fits,
                         workers, overwrite)
    spec_args = {**store.rows_args(settings, run_name, evaluation_name, source_run, roots, clip),
                 "history_start": checked["history"][0].isoformat(), "history_end": checked["history"][1].isoformat()}
    compared = {name: correction_store.source_name(source_run, name) for name in compare_with}
    results = {}
    for block, measure_settings in zip(blocks, checked["block_settings"]):
        results[tuple(block)] = score.score_block(output_dir, evaluation_name, source_run, run_name, roots, block,
                                                  measure_settings, clip, spec_args, compare_with, figures)
        score.print_block(results[tuple(block)], raw_name, measure_settings, compared)
    print(f"done: wall time {time.perf_counter() - started:.1f} s")
    show_inventory(store.model_folder(output_dir, run_name))
    show_inventory(store.benchmark_folder(output_dir, evaluation_name, source_run, run_name))
    return {"fits": len(fits), "dates": date_counts, "blocks": results}
