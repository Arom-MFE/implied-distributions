"""Store the benchmark's chances below each level, then score the chances of every density against what happened,
block by block: events.csv and its spec under the study folder, with the strict sample printed at a few distances."""
import re
import time

import pandas as pd

from correction import scoring, tilts
from correction import store as correction_store
from datapull import trading_calendar
from evaluation import store as evaluation_store
from evaluation.sample import DATE_PATTERN
from study import benchmark, chances, events
from study import store
from study.run_pooled import density_problems, is_int, name_list_problems, name_ok

METHOD = "study.run_events.run"
EVENTS_FILE = "events.csv"
PRINTED_SAMPLE = "strict"
PRINTED_DISTANCES = (5, 21, 63)


def _level_problems(levels) -> list:
    """Problems with the levels: not a non-empty list, a level that is not a whole number, not strictly rising."""
    if not isinstance(levels, list) or not levels:
        return [f"levels must be a non-empty list of whole numbers, got {levels!r}"]
    problems = []
    for level in levels:
        try:
            chances.chance_column(level)
        except ValueError as error:
            problems.append(f"levels: {error}")
    if not problems and any(later <= earlier for earlier, later in zip(levels, levels[1:])):
        problems.append(f"levels must rise strictly, got {levels!r}")
    return problems


def _history_problems(history_start, history_end) -> tuple:
    """(problems, (first, last) date of the history range or None)."""
    problems = [f"{label} must be a 'YYYY-MM-DD' text, got {value!r}"
                for label, value in (("history_start", history_start), ("history_end", history_end))
                if not isinstance(value, str) or re.fullmatch(DATE_PATTERN, value) is None]
    if problems:
        return problems, None
    try:
        sessions = trading_calendar.sessions_between(history_start, history_end)
    except ValueError as error:
        return [f"history_start and history_end: {error}"], None
    if not sessions:
        return [f"no NYSE session from history_start {history_start} to history_end {history_end}"], None
    return [], (trading_calendar.parse_date(history_start), trading_calendar.parse_date(history_end))


def _check_inputs(output_dir, evaluation_name, source_run, history_start, history_end, study_name, levels, corrections,
                  benchmarks, blocks, workers, overwrite) -> dict:
    """Raise one ValueError listing every problem; returns roots, history, each block's confidence level, the clip."""
    problems = [f"{label} must be lowercase letters, digits and underscores, got {value!r}"
                for label, value in (("evaluation_name", evaluation_name), ("source_run", source_run),
                                     ("study_name", study_name)) if not name_ok(value)]
    names_ok = not problems
    list_problems = name_list_problems("corrections", corrections) + name_list_problems("benchmarks", benchmarks)
    problems += list_problems
    if isinstance(corrections, list) and isinstance(benchmarks, list):
        problems += [f"{name!r} is both a correction and a benchmark" for name in corrections if name in benchmarks]
        if study_name in [*corrections, *benchmarks]:
            problems.append(f"study_name {study_name} is also the name of a correction or benchmark")
    problems += _level_problems(levels)
    history_problems, history = _history_problems(history_start, history_end)
    problems += history_problems
    block_problems = scoring.block_problems(blocks, history)
    problems += block_problems
    if not is_int(workers) or workers < 1:
        problems.append(f"workers must be an int of at least 1, got {workers!r}")
    if not isinstance(overwrite, bool):
        problems.append(f"overwrite must be True or False, got {overwrite!r}")
    roots, confidence_levels, position_clip = [], [], None
    # the disk is read only when the names are valid, so each missing folder or block is named on its own
    if names_ok:
        folder = store.study_folder(output_dir, evaluation_name, store.folder_name(source_run, study_name))
        if store.is_source(folder):
            problems.append(f"study folder {folder} holds rows of a source; choose another study_name")
        try:
            roots = correction_store.raw_roots(output_dir, evaluation_name, source_run)
            position_clip = correction_store.raw_position_clip(output_dir, evaluation_name, source_run, roots)
        except ValueError as error:
            problems.append(str(error))
        else:
            if not list_problems:
                problems += density_problems(output_dir, evaluation_name, source_run, roots, corrections,
                                             benchmarks)
            if not block_problems:
                block_settings, missing_blocks = scoring.raw_block_settings(output_dir, evaluation_name, source_run,
                                                                            blocks)
                problems += missing_blocks
                confidence_levels = [settings["confidence_level"] for settings in block_settings]
    if problems:
        raise ValueError("event study inputs have problems:\n  " + "\n  ".join(problems))
    return {"roots": roots, "history": history, "confidence_levels": confidence_levels,
            "position_clip": position_clip}


def _chance_spec(evaluation_name, source_run, benchmark_name, levels, position_clip) -> dict:
    """The record of what a benchmark's stored chances depend on."""
    return {"method": METHOD, "args": {"evaluation_name": evaluation_name, "source_run": source_run,
                                       "benchmark": benchmark_name, "levels": levels, "position_clip": position_clip}}


def _block_spec(evaluation_name, source_run, history, study_name, levels, corrections, benchmarks, block,
                confidence_level) -> dict:
    """The record of what one block's events depend on: the settings, the block and its confidence level."""
    start, end = (trading_calendar.parse_date(day).isoformat() for day in block)
    return {"method": METHOD, "args": {
        "evaluation_name": evaluation_name, "source_run": source_run, "history_start": history[0].isoformat(),
        "history_end": history[1].isoformat(), "study_name": study_name, "levels": levels,
        "corrections": corrections, "benchmarks": benchmarks, "block": [start, end],
        "confidence_level": confidence_level,
    }}


def _density_rows(output_dir, evaluation_name, source_run, name, roots, raw_rows, block):
    """The stored rows of a correction or benchmark over the block, checked to hold the raw rows' keys in order."""
    table = correction_store.load_rows(output_dir, evaluation_name, source_run, name, roots, *block)
    benchmark.check_keys(raw_rows, table, f"the stored rows of {name}")
    return table


def _block_events(output_dir, evaluation_name, source_run, study_name, roots, levels, corrections, benchmarks, block,
                  confidence_level) -> pd.DataFrame:
    """events.score of the raw density, each correction and each benchmark over one block, one after the other."""
    raw_name = correction_store.raw_source_name(source_run)
    started = time.perf_counter()
    raw_rows = evaluation_store.load_rows(output_dir, evaluation_name, raw_name, roots, *block)
    slices = tilts.aligned_slices(output_dir, source_run, roots, raw_rows, *block)
    raw = chances.raw_chances(raw_rows, slices, levels)
    tables = [events.score(raw_name, raw_rows, raw, raw, levels, confidence_level)]
    print(f"  scored {raw_name}: {len(tables[-1])} lines, {time.perf_counter() - started:.1f} s")
    for name in corrections:
        started = time.perf_counter()
        corrected = chances.correction_chances(output_dir, evaluation_name, source_run, name, roots, raw_rows, slices,
                                               raw, levels)
        table = _density_rows(output_dir, evaluation_name, source_run, name, roots, raw_rows, block)
        tables.append(events.score(name, table, corrected, raw, levels, confidence_level))
        print(f"  scored {name}: {len(tables[-1])} lines, {time.perf_counter() - started:.1f} s")
    folder = benchmark.study_folder(output_dir, evaluation_name, source_run, study_name)
    for name in benchmarks:
        started = time.perf_counter()
        stored = benchmark.load_chances(folder, roots, source_run, name, *block)
        benchmark.check_keys(raw_rows, stored, f"the stored chances of {name}")
        stored.index = raw_rows.index
        table = _density_rows(output_dir, evaluation_name, source_run, name, roots, raw_rows, block)
        tables.append(events.score(name, table, stored, raw, levels, confidence_level))
        print(f"  scored {name}: {len(tables[-1])} lines, {time.perf_counter() - started:.1f} s")
    return pd.concat(tables, ignore_index=True)


def _level_text(lines, column: str) -> str:
    """Row count and the column's value at each level of one density's lines, or that there are none."""
    if lines.empty:
        return "no line"
    values = ", ".join(f"{level:+d} {value:.3f}" for level, value in zip(lines["level"], lines[column]))
    return f"rows {int(lines['rows'].iloc[0])}: {values}"


def _print_block(table, names: list) -> None:
    """At each printed distance of the strict sample: what happened on the raw rows, then what each density priced."""
    lines = table[table["sample"] == PRINTED_SAMPLE]
    for distance in PRINTED_DISTANCES:
        at = lines[lines["distance"] == distance]
        happened = _level_text(at[at["density"] == names[0]], "happened")
        print(f"{PRINTED_SAMPLE}, distance {distance}, happened, {happened}")
        for name in names:
            print(f"  {name} priced, {_level_text(at[at['density'] == name], 'priced')}")


def run(data_dir, output_dir, evaluation_name: str, source_run: str, history_start, history_end, study_name: str,
        levels: list, corrections: list, benchmarks: list, blocks: list, workers: int, overwrite: bool) -> None:
    """Store each benchmark's chances over the history, then score, store and print every block."""
    started = time.perf_counter()
    checked = _check_inputs(output_dir, evaluation_name, source_run, history_start, history_end, study_name, levels,
                            corrections, benchmarks, blocks, workers, overwrite)
    roots, history = checked["roots"], checked["history"]
    name = store.folder_name(source_run, study_name)
    specs = [_block_spec(evaluation_name, source_run, history, study_name, levels, corrections, benchmarks, block,
                         level) for block, level in zip(blocks, checked["confidence_levels"])]
    # both settings guards run before any computation, so a mismatch stops the run with nothing written
    store.check_spec(output_dir, evaluation_name, name, [(block, spec["args"]) for block, spec in zip(blocks, specs)])
    folder = benchmark.study_folder(output_dir, evaluation_name, source_run, study_name)
    for benchmark_name in benchmarks:
        benchmark.ensure_spec(folder, roots, source_run, benchmark_name,
                              _chance_spec(evaluation_name, source_run, benchmark_name, levels,
                                           checked["position_clip"]))
    raw_name = correction_store.raw_source_name(source_run)
    print(f"event study {study_name}: evaluation {evaluation_name}, raw source {raw_name}, roots {', '.join(roots)}, "
          f"levels {levels}; {len(corrections)} corrections, benchmarks {', '.join(benchmarks)}; history {history[0]} "
          f"to {history[1]}; {workers} worker(s)")
    for benchmark_name in benchmarks:
        benchmark.run_dates(data_dir, output_dir, evaluation_name, source_run, study_name, benchmark_name, roots,
                            levels, history, workers, overwrite)
    names = [raw_name, *corrections, *benchmarks]
    for block, level, spec in zip(blocks, checked["confidence_levels"], specs):
        block_started = time.perf_counter()
        print(f"block {block[0]} to {block[1]}: bands at {level:.0%}")
        table = _block_events(output_dir, evaluation_name, source_run, study_name, roots, levels, corrections,
                              benchmarks, block, level)
        written = store.write_block(output_dir, evaluation_name, name, block, {EVENTS_FILE: table}, spec)
        print(f"block {block[0]} to {block[1]}: {len(table)} lines, wrote {written}")
        _print_block(table, names)
        print(f"block wall time {time.perf_counter() - block_started:.1f} s")
    print(f"done: wall time {time.perf_counter() - started:.1f} s")
