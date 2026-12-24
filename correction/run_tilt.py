"""Hold a price of risk fixed or learn it on each fit date from closed expiries, correct the raw rows with the power
tilt or the Sharpe shift at the price in force, store the fits, the row parameters and the corrected rows, and score
them block by block against raw and against other corrections."""
import re
import time

import numpy as np

from correction import apply, scoring, store, tilts, training
from datapull import show_inventory, trading_calendar
from evaluation import rows
from evaluation import store as evaluation_store
from rnd import pipeline

# levels at which the spread of the shift or the log normaliser over the corrected rows is printed
SPREAD_LEVELS = {"lowest": 0.0, "median": 0.5, "highest": 1.0}
SPREAD_COLUMN = {store.POWER_METHOD: "log_normaliser", store.SHARPE_METHOD: "shift"}
# falls of the raw distribution that the tilt's running maximum removes: rows above the first are counted,
# rows above the second also by sample
SMALL_FALL = 1e-9
LARGE_FALL = 1e-6


def _names_ok(evaluation_name, source_run, correction_name) -> bool:
    """True when the three names are lowercase letters, digits and underscores."""
    return all(isinstance(value, str) and re.fullmatch(evaluation_store.NAME_PATTERN, value)
               for value in (evaluation_name, source_run, correction_name))


def _raw_folder_names(source_run: str) -> list:
    """Folder names of the raw sources of source_run."""
    return [evaluation_store.source_name(source_run, source) for source in rows.SOURCES]


def _name_problems(output_dir, evaluation_name, source_run, correction_name) -> list:
    """Problems with the names, and a correction folder that is a raw source's or holds curves or state."""
    problems = []
    names = (("evaluation_name", evaluation_name), ("source_run", source_run), ("correction_name", correction_name))
    for label, value in names:
        if not isinstance(value, str) or not re.fullmatch(evaluation_store.NAME_PATTERN, value):
            problems.append(f"{label} must be lowercase letters, digits and underscores, got {value!r}")
    if problems:
        return problems
    folder_name = store.source_name(source_run, correction_name)
    if folder_name in _raw_folder_names(source_run):
        problems.append(f"correction folder {folder_name} is the folder of a raw source; choose another correction_name")
    elif store.holds_curves(output_dir, evaluation_name, source_run, correction_name):
        problems.append(f"correction folder {folder_name} holds curves of a curve correction; "
                        f"choose another correction_name")
    elif store.holds_state(output_dir, evaluation_name, source_run, correction_name):
        problems.append(f"correction folder {folder_name} holds the state of a state correction; "
                        f"choose another correction_name")
    return problems


def _compare_problems(output_dir, evaluation_name, source_run, correction_name, roots, compare_with) -> list:
    """Problems with compare_with: not a list of names, this correction, a repeat, a raw source, no stored rows."""
    if not isinstance(compare_with, list):
        return [f"compare_with must be a list of correction names, got {compare_with!r}"]
    problems = []
    check_disk = _names_ok(evaluation_name, source_run, correction_name)
    for name in compare_with:
        if not isinstance(name, str) or not re.fullmatch(evaluation_store.NAME_PATTERN, name):
            problems.append(f"compare_with: {name!r} is not a name of lowercase letters, digits and underscores")
        elif name == correction_name:
            problems.append(f"compare_with names this correction, {name}")
        elif check_disk and store.source_name(source_run, name) in _raw_folder_names(source_run):
            problems.append(f"compare_with: {store.source_name(source_run, name)} is a raw source, not a correction")
        # roots is empty when the raw rows could not be read; that problem is listed on its own
        elif check_disk and roots and not store.has_rows(output_dir, evaluation_name, source_run, name, roots):
            problems.append(
                f"compare_with: {name} has no stored corrected rows for {evaluation_store.roots_folder(roots)} under "
                f"evaluation {evaluation_name}; run scripts/run_correction.py, scripts/run_state_correction.py or "
                f"scripts/run_tilt_correction.py with CORRECTION_NAME {name} first"
            )
    repeated = sorted({repr(name) for name in compare_with if compare_with.count(name) > 1})
    if repeated:
        problems.append(f"compare_with names {', '.join(repeated)} more than once")
    return problems


def _check_inputs(output_dir, evaluation_name, source_run, history_start, history_end, correction_name, method,
                  settings, blocks, compare_with, figures) -> tuple:
    """Raise one ValueError listing every problem; returns the roots, history sessions, fit dates and block settings."""
    name_problems = _name_problems(output_dir, evaluation_name, source_run, correction_name)
    problems = list(name_problems)
    try:
        tilts.validate_settings(method, settings)
        settings_ok = True
    except ValueError as error:
        problems.append(str(error).replace("\n", "\n  "))
        settings_ok = False
    sessions, dates, history = [], [], None
    try:
        sessions = trading_calendar.sessions_between(history_start, history_end)
    except ValueError as error:
        problems.append(f"HISTORY_START and HISTORY_END: {error}")
    else:
        if not sessions:
            problems.append(f"no NYSE session from HISTORY_START {history_start} to HISTORY_END {history_end}")
        history = (trading_calendar.parse_date(history_start), trading_calendar.parse_date(history_end))
    # fit dates follow from the settings and the range, so they are checked only when both are readable
    if sessions and settings_ok:
        try:
            dates = training.fit_dates(history_start, history_end, settings["refit"], settings["first_fit_date"])
        except ValueError as error:
            problems.append(f"fit dates: {error}")
    block_problems = scoring.block_problems(blocks, history)
    problems += block_problems
    roots, block_settings = [], []
    # the roots come from the raw rows; the raw results are read only when those rows exist and the blocks are valid,
    # so each block missing on disk is named on its own
    if not name_problems:
        try:
            roots = store.raw_roots(output_dir, evaluation_name, source_run)
        except ValueError as error:
            problems.append(str(error))
        else:
            if not block_problems:
                block_settings, missing_blocks = scoring.raw_block_settings(output_dir, evaluation_name, source_run,
                                                                            blocks)
                problems += missing_blocks
    problems += _compare_problems(output_dir, evaluation_name, source_run, correction_name, roots, compare_with)
    if not isinstance(figures, bool):
        problems.append(f"figures must be True or False, got {figures!r}")
    if problems:
        raise ValueError("tilt correction run inputs have problems:\n  " + "\n  ".join(problems))
    return roots, sessions, dates, block_settings


def _print_fits(table) -> dict:
    """Fits by status, the first ok fit date, the lowest and highest ok price of risk, and the last fit."""
    counts = {status: int(count) for status, count in table["status"].value_counts().items()}
    print("fits by status: " + ", ".join(f"{status} {count}" for status, count in counts.items()))
    ok = table[table["status"] == pipeline.OK]
    if ok.empty:
        print("no fit with status ok")
    else:
        lowest, highest = ok.loc[ok["price_of_risk"].idxmin()], ok.loc[ok["price_of_risk"].idxmax()]
        print(f"first fit date with status ok: {ok['fit_date'].iloc[0]}; price of risk over the ok fits: lowest "
              f"{lowest['price_of_risk']:.6g} on {lowest['fit_date']}, highest {highest['price_of_risk']:.6g} on "
              f"{highest['fit_date']}")
    last = table.iloc[-1]
    print(f"last fit date {last['fit_date']}: {last['status']}, price of risk {last['price_of_risk']:.6g}")
    return counts


def _spread_line(params, method: str) -> str:
    """Lowest, median and highest of the shift (sharpe) or the log normaliser (power) over the corrected rows."""
    column = SPREAD_COLUMN[method]
    corrected = params[params["reason"] == apply.CORRECTED]
    if corrected.empty:
        return f"no corrected rows, so no spread of {column}"
    values = np.quantile(corrected[column].to_numpy(dtype=float), list(SPREAD_LEVELS.values()))
    shown = ", ".join(f"{label} {value:.6g}" for label, value in zip(SPREAD_LEVELS, values))
    return f"{column} over the {len(corrected)} corrected rows: {shown}"


def _fall_line(raw_rows, params, values) -> str:
    """Corrected rows on which the raw distribution falls, and how many of the larger falls sit in each sample."""
    corrected = (params["reason"] == apply.CORRECTED).to_numpy(dtype=bool)
    fall = values["largest_fall"].to_numpy(dtype=float)
    small, large = corrected & (fall > SMALL_FALL), corrected & (fall > LARGE_FALL)
    largest = fall[corrected].max() if corrected.any() else np.nan
    strict = int((large & raw_rows["in_strict"].to_numpy(dtype=bool)).sum())
    extended = int((large & raw_rows["in_extended"].to_numpy(dtype=bool)).sum())
    return (f"raw distribution falls on corrected rows: above {SMALL_FALL:g} on {int(small.sum())}, largest "
            f"{largest:.3g}; above {LARGE_FALL:g} on {int(large.sum())}, of them strict {strict}, extended {extended}")


def _pairs(output_dir, evaluation_name: str, source_run: str, roots: list, history_start, history_end, corrected,
           compare_with: list) -> dict:
    """Each compared correction's name: (its folder name, this table, its stored rows), flags kept where both correct."""
    pairs = {}
    for name in compare_with:
        other = store.load_rows(output_dir, evaluation_name, source_run, name, roots, history_start, history_end)
        pairs[name] = (store.source_name(source_run, name), *apply.matched_pair(corrected, other))
    return pairs


def run(output_dir, evaluation_name: str, source_run: str, history_start, history_end, correction_name: str,
        method: str, settings: dict, blocks: list, compare_with: list, figures: bool) -> dict:
    """Correct and store the raw rows at a fixed or learned price of risk; score each block against raw and corrections."""
    started = time.perf_counter()
    roots, sessions, dates, block_settings = _check_inputs(output_dir, evaluation_name, source_run, history_start,
                                                           history_end, correction_name, method, settings, blocks,
                                                           compare_with, figures)
    raw_name = store.raw_source_name(source_run)
    print(
        f"tilt correction {correction_name} ({method}, price of risk {settings['price_of_risk']}): evaluation "
        f"{evaluation_name}, raw source {raw_name}, roots {', '.join(roots)}; sessions {sessions[0].date} to "
        f"{sessions[-1].date}, {len(sessions)} session(s)"
    )
    position_clip = store.raw_position_clip(output_dir, evaluation_name, source_run, roots)
    used = tilts.used_settings(method, settings)
    # the settings guard runs before anything is built, so a mismatch stops the run with nothing written
    store.ensure_tilt_settings(output_dir, evaluation_name, source_run, correction_name, roots, method, history_start,
                               position_clip, used)
    raw_rows = evaluation_store.load_rows(output_dir, evaluation_name, raw_name, roots, history_start, history_end)
    if raw_rows.empty:
        raise ValueError(f"{raw_name} holds no rows for {', '.join(roots)} from {history_start} to {history_end}")
    slices = None
    if method == store.POWER_METHOD:
        slices = tilts.aligned_slices(output_dir, source_run, roots, raw_rows, history_start, history_end)
        print(f"matched {len(slices)} slices rows of {source_run} to the raw rows")
    table = tilts.fit_all(raw_rows, slices, dates, method, settings, roots)
    written = store.write_fits(output_dir, evaluation_name, source_run, correction_name, roots, table)
    folder = store.correction_folder(output_dir, evaluation_name, source_run, correction_name)
    print(f"wrote {written} fit date file(s) under {folder}")
    fit_counts = _print_fits(table)
    tilt_started = time.perf_counter()
    params, values = tilts.row_parameters(raw_rows, slices, table, method, settings)
    print(f"row parameters of {len(params)} rows in {time.perf_counter() - tilt_started:.1f} s")
    param_files = store.write_params(output_dir, evaluation_name, source_run, correction_name, roots, params)
    print(f"wrote {param_files} session(s) of row parameters")
    corrected = tilts.corrected_rows(raw_rows, params, values, method, position_clip)
    # both guards run before any row file is written
    tilts.check_no_look_ahead(raw_rows, params, settings)
    apply.check_only_positions_changed(raw_rows, corrected, params)
    row_files = store.write_rows(output_dir, evaluation_name, source_run, correction_name, roots, corrected)
    print(f"wrote {row_files} session(s) of corrected rows, {len(corrected)} rows")
    counts = scoring.correction_counts(raw_rows, corrected, params["reason"], position_clip)
    scoring.print_correction(counts, position_clip)
    print(_spread_line(params, method))
    if method == store.POWER_METHOD:
        print(_fall_line(raw_rows, params, values))
    pairs = _pairs(output_dir, evaluation_name, source_run, roots, history_start, history_end, corrected,
                   compare_with)
    tables = {"corrected": corrected, "baseline": apply.matched_baseline(raw_rows, corrected)}
    record = {
        "name": store.source_name(source_run, correction_name), "baseline": raw_name, "method": store.TILT_METHOD,
        "args": {**store.tilt_settings_args(evaluation_name, source_run, correction_name, method, roots,
                                            history_start, position_clip, used),
                 "history_end": trading_calendar.parse_date(history_end).isoformat()},
    }
    compared = {name: folder_name for name, (folder_name, _, _) in pairs.items()}
    for block, measure_settings in zip(blocks, block_settings):
        results = scoring.score_block(output_dir, evaluation_name, tables, block, measure_settings, record,
                                      position_clip, figures, pairs)
        scoring.print_block(results, raw_name, measure_settings, compared)
    print(f"done: wall time {time.perf_counter() - started:.1f} s")
    show_inventory(folder)
    return {"fit dates": len(dates), "fit files": written, **fit_counts, "param files": param_files,
            "row files written": row_files, **counts}
