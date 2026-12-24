"""Pool the log score gain of every density over raw and over the benchmarks across distances, with block bootstrap
bands over trade dates, the win rate, and the best mix weight of each option-implied density with each benchmark;
store each block's tables and print them."""
import re
import time

from correction import scoring
from correction import store as correction_store
from datapull import trading_calendar
from evaluation import measures, rows
from evaluation import store as evaluation_store
from study import bootstrap, pooled, sources
from study import store

METHOD = "study.run_pooled.run"
GAIN_FILE = "pooled_gain.csv"
MIX_FILE = "mix_weight.csv"


def is_int(value) -> bool:
    """True for an int that is not a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def name_ok(value) -> bool:
    """True for a name of lowercase letters, digits and underscores."""
    return isinstance(value, str) and re.fullmatch(evaluation_store.NAME_PATTERN, value) is not None


def name_list_problems(label: str, names) -> list:
    """Problems with a list of density names: not a non-empty list, a bad name, a repeat."""
    if not isinstance(names, list) or not names:
        return [f"{label} must be a non-empty list of names, got {names!r}"]
    problems = [f"{label}: {name!r} is not a name of lowercase letters, digits and underscores"
                for name in names if not name_ok(name)]
    repeated = sorted({repr(name) for name in names if names.count(name) > 1})
    if repeated:
        problems.append(f"{label} names {', '.join(repeated)} more than once")
    return problems


def density_problems(output_dir, evaluation_name, source_run, roots, corrections, benchmarks) -> list:
    """Problems with the corrections and benchmarks: a raw source's folder, no stored rows."""
    problems = []
    raw_folders = [evaluation_store.source_name(source_run, source) for source in rows.SOURCES]
    for name in [*corrections, *benchmarks]:
        if correction_store.source_name(source_run, name) in raw_folders:
            problems.append(f"{correction_store.source_name(source_run, name)} is a raw source, not a correction")
        elif not correction_store.has_rows(output_dir, evaluation_name, source_run, name, roots):
            problems.append(f"{name} has no stored rows for {evaluation_store.roots_folder(roots)} under evaluation "
                            f"{evaluation_name}")
    return problems


def bucket_problems(distance_buckets) -> list:
    """Problems with the buckets: not a non-empty list of int pairs, low below 1 or above high, not rising apart."""
    if not isinstance(distance_buckets, list) or not distance_buckets:
        return [f"distance_buckets must be a non-empty list of (low, high) pairs, got {distance_buckets!r}"]
    problems, previous_high = [], None
    for bucket in distance_buckets:
        if not (isinstance(bucket, (tuple, list)) and len(bucket) == 2 and all(is_int(day) for day in bucket)):
            problems.append(f"bucket {bucket!r} must be a pair of ints")
            continue
        low, high = bucket
        if low < 1 or low > high:
            problems.append(f"bucket {bucket!r} must have low at least 1 and at most high")
        if previous_high is not None and low <= previous_high:
            problems.append(f"bucket {bucket!r} must start above the previous bucket's high {previous_high}")
        previous_high = high
    return problems


def _number_problems(block_sessions, draws, seed, mix_step) -> list:
    """Problems with the bootstrap settings and the mix step."""
    problems = [f"{label} must be an int of at least {lowest}, got {value!r}"
                for label, value, lowest in (("block_sessions", block_sessions, 1), ("draws", draws, 1),
                                             ("seed", seed, 0))
                if not is_int(value) or value < lowest]
    try:
        pooled.mix_weights(mix_step)
    except ValueError as error:
        problems.append(str(error))
    return problems


def _check_inputs(output_dir, evaluation_name, source_run, study_name, corrections, benchmarks, sample,
                  distance_buckets, blocks, block_sessions, draws, seed, mix_step) -> tuple:
    """Raise one ValueError listing every problem; returns the roots and each block's confidence level."""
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
    if sample not in measures.SAMPLES:
        problems.append(f"sample must be one of {list(measures.SAMPLES)}, got {sample!r}")
    problems += bucket_problems(distance_buckets)
    problems += _number_problems(block_sessions, draws, seed, mix_step)
    block_problems = scoring.block_problems(blocks, None)
    problems += block_problems
    roots, levels = [], []
    # the disk is read only when the names are valid, so each missing folder or block is named on its own
    if names_ok:
        folder = store.study_folder(output_dir, evaluation_name, store.folder_name(source_run, study_name))
        if store.is_source(folder):
            problems.append(f"study folder {folder} holds rows of a source; choose another study_name")
        try:
            roots = correction_store.raw_roots(output_dir, evaluation_name, source_run)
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
                levels = [settings["confidence_level"] for settings in block_settings]
    if problems:
        raise ValueError("pooled study inputs have problems:\n  " + "\n  ".join(problems))
    return roots, levels


def _spec(evaluation_name, source_run, study_name, corrections, benchmarks, sample, distance_buckets, block_sessions,
          draws, seed, mix_step, block, confidence_level) -> dict:
    """The record of what one block's results depend on: every setting, the block and its confidence level."""
    start, end = (trading_calendar.parse_date(day).isoformat() for day in block)
    return {"method": METHOD, "args": {
        "evaluation_name": evaluation_name, "source_run": source_run, "study_name": study_name,
        "corrections": corrections, "benchmarks": benchmarks, "sample": sample,
        "distance_buckets": [list(bucket) for bucket in distance_buckets], "block_sessions": block_sessions,
        "draws": draws, "seed": seed, "mix_step": mix_step, "block": [start, end],
        "confidence_level": confidence_level,
    }}


def _line_at(lines, low: int, high: int):
    """The one line of lines for distances low to high."""
    return lines[(lines["distance_low"] == low) & (lines["distance_high"] == high)].iloc[0]


def _print_block(gain, mix, distance_groups: list) -> None:
    """One line per pair: all distances with band and win rate, then each bucket; one line per mix."""
    everything, buckets = distance_groups[-1], distance_groups[:-1]
    print(f"gain, distances {everything[0]}-{everything[1]}: estimate [band] win rate [band] | estimate at "
          + ", ".join(f"{low}-{high}" for low, high in buckets))
    for (this, other), lines in gain.groupby(["this", "other"], sort=False):
        whole = _line_at(lines, *everything)
        parts = " ".join(f"{_line_at(lines, low, high)['estimate']:+.4f}" for low, high in buckets)
        print(f"  {this} - {other}: {whole['estimate']:+.4f} [{whole['band_low']:+.4f}, {whole['band_high']:+.4f}] "
              f"win {whole['win_rate']:.3f} [{whole['win_low']:.3f}, {whole['win_high']:.3f}] | {parts}")
    print(f"mix, distances {everything[0]}-{everything[1]}: weight of the density [band], gain over the density alone")
    for _, line in mix.groupby(["density", "benchmark"], sort=False):
        whole = _line_at(line, *everything)
        print(f"  {whole['density']} + {whole['benchmark']}: {whole['weight']:.2f} [{whole['weight_low']:.2f}, "
              f"{whole['weight_high']:.2f}] mix_gain {whole['mix_gain']:.5f}")


def run(output_dir, evaluation_name: str, source_run: str, study_name: str, corrections: list, benchmarks: list,
        sample: str, distance_buckets: list, blocks: list, block_sessions: int, draws: int, seed: int,
        mix_step: float) -> None:
    """Compute, store and print the pooled gains and mix weights of every block."""
    started = time.perf_counter()
    roots, levels = _check_inputs(output_dir, evaluation_name, source_run, study_name, corrections, benchmarks,
                                  sample, distance_buckets, blocks, block_sessions, draws, seed, mix_step)
    name = store.folder_name(source_run, study_name)
    specs = [_spec(evaluation_name, source_run, study_name, corrections, benchmarks, sample, distance_buckets,
                   block_sessions, draws, seed, mix_step, block, level) for block, level in zip(blocks, levels)]
    # the settings guard runs before any row is read, so a mismatch stops the run with nothing written
    store.check_spec(output_dir, evaluation_name, name, [(block, spec["args"]) for block, spec in zip(blocks, specs)])
    raw_name = correction_store.raw_source_name(source_run)
    flag = measures.SAMPLES[sample]
    weights = pooled.mix_weights(mix_step)
    distance_groups = pooled.groups(distance_buckets)
    pairs = pooled.gain_pairs(raw_name, corrections, benchmarks)
    mixes = [(density, benchmark) for density in [raw_name, *corrections] for benchmark in benchmarks]
    print(f"pooled study {study_name}: evaluation {evaluation_name}, raw source {raw_name}, roots {', '.join(roots)}, "
          f"sample {sample}; {len(pairs)} pairs and {len(mixes)} mixes over {len(distance_groups)} distance groups")
    for block, level, spec in zip(blocks, levels, specs):
        block_started = time.perf_counter()
        tables = sources.block_rows(output_dir, evaluation_name, source_run, roots, [*corrections, *benchmarks],
                                    block, sample)
        dates = sources.trade_dates(block)
        counts = bootstrap.draw_counts(len(dates), block_sessions, draws, seed)
        gain = pooled.gain_table(tables, pairs, distance_groups, flag, dates, counts, level)
        mix = pooled.mix_table(tables, mixes, distance_groups, flag, dates, counts, weights, level)
        folder = store.write_block(output_dir, evaluation_name, name, block, {GAIN_FILE: gain, MIX_FILE: mix}, spec)
        print(f"block {block[0]} to {block[1]}: {len(dates)} trade dates, {draws} draws of {block_sessions}-session "
              f"blocks, bands at {level:.0%}; wrote {folder}")
        _print_block(gain, mix, distance_groups)
        print(f"block wall time {time.perf_counter() - block_started:.1f} s")
    print(f"done: wall time {time.perf_counter() - started:.1f} s")
