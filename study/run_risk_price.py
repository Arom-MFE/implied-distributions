"""Find the price of risk the closes ask for by group of rows: the power risk aversion and the Sharpe ratio, the
premium and variance ratio of the raw density and of each power run, and the gain at every price, with block bootstrap
bands over trade dates; store each block's tables and print them."""
import numbers
import time

import numpy as np

from correction import apply, scoring, tilts
from correction import store as correction_store
from correction.normal import fit as normal_fit
from correction.power import fit
from correction.power.curve import LAST_QUOTE
from datapull import trading_calendar
from evaluation import measures
from evaluation import store as evaluation_store
from study import bootstrap, risk_price, sources
from study import store
from study.run_pooled import bucket_problems, is_int, name_list_problems, name_ok

METHOD = "study.run_risk_price.run"
PRICE_FILE = "price_of_risk.csv"
PREMIUM_FILE = "premium.csv"
VARIANCE_FILE = "variance_ratio.csv"
GAIN_FILE = "gain_by_price.csv"
PARAMS_COLUMNS = [*tilts.KEY_COLUMNS, "mean_log_return", "variance_log_return", "reason"]


def _power_run_problems(output_dir, evaluation_name, source_run, roots, power_runs) -> list:
    """Problems with the power runs: no stored rows, not a tilt correction, a method other than power."""
    problems = []
    for name in power_runs:
        if not correction_store.has_rows(output_dir, evaluation_name, source_run, name, roots):
            problems.append(f"{name} has no stored rows for {evaluation_store.roots_folder(roots)} under evaluation "
                            f"{evaluation_name}")
            continue
        if not correction_store.holds_tilt(output_dir, evaluation_name, source_run, name):
            problems.append(f"{name} holds no fits written by {correction_store.TILT_METHOD}")
            continue
        try:
            method = correction_store.read_tilt_settings(output_dir, evaluation_name, source_run, name, roots)["method"]
        except ValueError as error:
            problems.append(str(error))
            continue
        if method != correction_store.POWER_METHOD:
            problems.append(f"{name} is a {method} tilt, not a {correction_store.POWER_METHOD} tilt")
    return problems


def _cap_problems(cap) -> list:
    """Problems with the cap: neither the last quote nor a number strictly between the lowest level and 1."""
    if isinstance(cap, str) and cap == LAST_QUOTE:
        return []
    if isinstance(cap, numbers.Real) and not isinstance(cap, bool) and tilts.MIN_CAP_LEVEL < cap < 1:
        return []
    return [f"cap must be {LAST_QUOTE!r} or a number strictly between {tilts.MIN_CAP_LEVEL} and 1, got {cap!r}"]


def _grid_problems(search_limit, search_step, sharpe_limit, sharpe_step) -> list:
    """Problems with the power search grid and the Sharpe ratio grid."""
    problems = []
    for label, limit, step in (("power grid", search_limit, search_step), ("sharpe grid", sharpe_limit, sharpe_step)):
        try:
            fit.prices(limit, step)
        except ValueError as error:
            problems.append(f"{label}: {error}")
    return problems


def _count_problems(sessions_per_year, vol_reference_distance, vol_groups, block_sessions, draws, seed) -> list:
    """Problems with the settings that must be ints of at least 1 (the seed at least 0)."""
    return [f"{label} must be an int of at least {lowest}, got {value!r}"
            for label, value, lowest in (("sessions_per_year", sessions_per_year, 1),
                                         ("vol_reference_distance", vol_reference_distance, 1),
                                         ("vol_groups", vol_groups, 1), ("block_sessions", block_sessions, 1),
                                         ("draws", draws, 1), ("seed", seed, 0))
            if not is_int(value) or value < lowest]


def _core_problems(core_distances) -> list:
    """Problems with the core distances: not a non-empty list of ints of at least 1, not rising, a repeat."""
    if not (isinstance(core_distances, list) and core_distances
            and all(is_int(day) and day >= 1 for day in core_distances)):
        return [f"core_distances must be a non-empty list of ints of at least 1, got {core_distances!r}"]
    if any(later <= earlier for earlier, later in zip(core_distances, core_distances[1:])):
        return [f"core_distances must rise with no repeats, got {core_distances!r}"]
    return []


def _disk_problems(output_dir, evaluation_name, source_run, study_name, power_runs, blocks, check_runs,
                   check_blocks) -> tuple:
    """(problems, roots, levels) from the stored folders: the study folder, the power runs, the blocks' levels."""
    problems, roots, levels = [], [], []
    folder = store.study_folder(output_dir, evaluation_name, store.folder_name(source_run, study_name))
    if store.is_source(folder):
        problems.append(f"study folder {folder} holds rows of a source; choose another study_name")
    try:
        roots = correction_store.raw_roots(output_dir, evaluation_name, source_run)
    except ValueError as error:
        return problems + [str(error)], roots, levels
    if check_runs:
        problems += _power_run_problems(output_dir, evaluation_name, source_run, roots, power_runs)
    if check_blocks:
        block_settings, missing_blocks = scoring.raw_block_settings(output_dir, evaluation_name, source_run, blocks)
        problems += missing_blocks
        levels = [settings["confidence_level"] for settings in block_settings]
    return problems, roots, levels


def _check_inputs(output_dir, evaluation_name, source_run, study_name, power_runs, sample, cap, search_limit,
                  search_step, sessions_per_year, core_distances, distance_buckets, vol_reference_distance,
                  vol_groups, sharpe_limit, sharpe_step, blocks, block_sessions, draws, seed) -> tuple:
    """Raise one ValueError listing every problem; returns the roots and each block's confidence level."""
    problems = [f"{label} must be lowercase letters, digits and underscores, got {value!r}"
                for label, value in (("evaluation_name", evaluation_name), ("source_run", source_run),
                                     ("study_name", study_name)) if not name_ok(value)]
    names_ok = not problems
    list_problems = name_list_problems("power_runs", power_runs)
    problems += list_problems
    if isinstance(power_runs, list) and study_name in power_runs:
        problems.append(f"study_name {study_name} is also the name of a power run")
    if sample not in measures.SAMPLES:
        problems.append(f"sample must be one of {list(measures.SAMPLES)}, got {sample!r}")
    problems += _cap_problems(cap) + _grid_problems(search_limit, search_step, sharpe_limit, sharpe_step)
    problems += _count_problems(sessions_per_year, vol_reference_distance, vol_groups, block_sessions, draws, seed)
    problems += _core_problems(core_distances) + bucket_problems(distance_buckets)
    block_problems = scoring.block_problems(blocks, None)
    problems += block_problems
    roots, levels = [], []
    # the disk is read only when the names are valid, so each missing folder or block is named on its own
    if names_ok:
        disk, roots, levels = _disk_problems(output_dir, evaluation_name, source_run, study_name, power_runs, blocks,
                                             not list_problems, not block_problems)
        problems += disk
    if problems:
        raise ValueError("risk price study inputs have problems:\n  " + "\n  ".join(problems))
    return roots, levels


def _spec(settings: dict, block, confidence_level: float) -> dict:
    """The record of what one block's results depend on: every setting, the block and its confidence level."""
    start, end = (trading_calendar.parse_date(day).isoformat() for day in block)
    return {"method": METHOD, "args": {**settings, "block": [start, end], "confidence_level": confidence_level}}


def _block_rows(output_dir, evaluation_name, source_run, roots, block, sample) -> tuple:
    """(rows, slices): the raw rows traded in the block with the sample flag set, and their slices."""
    raw_name = correction_store.raw_source_name(source_run)
    start, end = block
    rows = evaluation_store.load_rows(output_dir, evaluation_name, raw_name, roots, start, end)
    if rows.empty:
        raise ValueError(f"{raw_name} holds no rows from {start} to {end}")
    rows = rows[rows[measures.SAMPLES[sample]].astype(bool).to_numpy()].reset_index(drop=True)
    without_z = rows["z"].isna()
    if without_z.any():
        raise ValueError(f"{int(without_z.sum())} rows of the {sample} sample from {start} to {end} have no z")
    return rows, tilts.aligned_slices(output_dir, source_run, roots, rows, start, end)


def _power_moments(output_dir, evaluation_name, source_run, name, roots, rows, block) -> tuple:
    """(mean, variance) of the log return under a power run, one per row: stored where the run corrects the row,
    missing elsewhere."""
    params = correction_store.load_params(output_dir, evaluation_name, source_run, name, roots, *block,
                                          columns=PARAMS_COLUMNS)
    doubled = params.duplicated(tilts.KEY_COLUMNS)
    if doubled.any():
        raise ValueError(f"{int(doubled.sum())} row parameters of {name} repeat root, asof_date and expiration")
    matched = rows[tilts.KEY_COLUMNS].merge(params, on=tilts.KEY_COLUMNS, how="left", indicator=True)
    missing = (matched["_merge"] != "both").to_numpy()
    if missing.any():
        raise ValueError(f"{int(missing.sum())} of {len(rows)} rows have no row parameters in {name}")
    corrected = (matched["reason"] == apply.CORRECTED).to_numpy()
    mean = np.where(corrected, matched["mean_log_return"].to_numpy(dtype=float), np.nan)
    variance = np.where(corrected, matched["variance_log_return"].to_numpy(dtype=float), np.nan)
    bad = corrected & ~(np.isfinite(mean) & np.isfinite(variance))
    if bad.any():
        raise ValueError(f"{int(bad.sum())} rows corrected by {name} lack a finite mean or variance")
    return mean, variance


def _block_tables(output_dir, roots, block, level, settings: dict, prices, sharpe_prices) -> dict:
    """The four tables of one block, keyed by file name; prints the rows left out of the groups and the gains."""
    evaluation_name, source_run, cap = settings["evaluation_name"], settings["source_run"], settings["cap"]
    rows, slices = _block_rows(output_dir, evaluation_name, source_run, roots, block, settings["sample"])
    groups = risk_price.groups(rows, settings["core_distances"], settings["distance_buckets"],
                               settings["vol_reference_distance"], settings["vol_groups"])
    print(f"{len(rows)} rows on {rows['asof_date'].nunique()} trade dates; {int((~groups[0][2]).sum())} fall outside "
          f"distances {settings['distance_buckets'][0][0]}-{settings['distance_buckets'][-1][1]}")
    dates = sources.trade_dates(block)
    counts = bootstrap.draw_counts(len(dates), settings["block_sessions"], settings["draws"], settings["seed"])
    gains = tilts.search_gains(rows, slices, cap, prices)
    print(f"{int((~np.isfinite(gains).all(axis=1)).sum())} rows have no power gains and are left out of every power "
          f"statistic")
    scale = normal_fit.scale(rows, {"sessions_per_year": settings["sessions_per_year"]})
    moments = {correction_store.raw_source_name(source_run): risk_price.raw_moments(rows, slices, cap)}
    for name in settings["power_runs"]:
        moments[name] = _power_moments(output_dir, evaluation_name, source_run, name, roots, rows, block)
    curve_groups = [group for group in groups if group[0] in (risk_price.ALL, risk_price.BUCKET)]
    return {
        PRICE_FILE: risk_price.price_of_risk_table(rows, groups, gains, scale, dates, counts, prices, level),
        PREMIUM_FILE: risk_price.premium_table(rows, groups, moments, dates, counts, level),
        VARIANCE_FILE: risk_price.variance_ratio_table(rows, groups, moments, dates, counts, level),
        GAIN_FILE: risk_price.gain_by_price_table(rows, curve_groups, gains, scale, dates, counts, prices,
                                                  sharpe_prices, level),
    }


def _print_prices(price) -> None:
    """Risk aversion and Sharpe ratio with bands for all, each bucket and each volatility group."""
    print("price of risk: risk aversion [band] | Sharpe ratio [band]")
    for line in price[price["group_kind"] != risk_price.DISTANCE_KIND].itertuples():
        limit = " at the search limit" if line.at_search_limit else ""
        print(f"  {line.group_kind} {line.group}, {line.rows} rows: {line.risk_aversion:.2f} "
              f"[{line.risk_aversion_low:.2f}, {line.risk_aversion_high:.2f}]{limit} | {line.sharpe:.3f} "
              f"[{line.sharpe_low:.3f}, {line.sharpe_high:.3f}]")


def _print_densities(premium, variance, core_distances: list) -> None:
    """Implied and realised premium of group all, and the variance ratio at the core distances, per density."""
    print("premium per year, group all: implied, realised, gap [band]")
    for line in premium[premium["group_kind"] == risk_price.ALL].itertuples():
        print(f"  {line.density}, {line.rows} rows: implied {line.implied:+.4f} realised {line.realised:+.4f} "
              f"gap {line.gap:+.4f} [{line.gap_low:+.4f}, {line.gap_high:+.4f}]")
    print(f"variance ratio at distances {', '.join(str(day) for day in core_distances)}")
    at_core = variance[variance["group_kind"] == risk_price.DISTANCE_KIND]
    for density, lines in at_core.groupby("density", sort=False):
        print(f"  {density}: " + " ".join(f"{ratio:.3f}" for ratio in lines["ratio"]))


def run(output_dir, evaluation_name: str, source_run: str, study_name: str, power_runs: list, sample: str, cap,
        search_limit: float, search_step: float, sessions_per_year: int, core_distances: list,
        distance_buckets: list, vol_reference_distance: int, vol_groups: int, sharpe_limit: float,
        sharpe_step: float, blocks: list, block_sessions: int, draws: int, seed: int) -> None:
    """Compute, store and print the price of risk tables of every block."""
    started = time.perf_counter()
    roots, levels = _check_inputs(output_dir, evaluation_name, source_run, study_name, power_runs, sample, cap,
                                  search_limit, search_step, sessions_per_year, core_distances, distance_buckets,
                                  vol_reference_distance, vol_groups, sharpe_limit, sharpe_step, blocks,
                                  block_sessions, draws, seed)
    settings = {
        "evaluation_name": evaluation_name, "source_run": source_run, "study_name": study_name,
        "power_runs": power_runs, "sample": sample, "cap": cap, "search_limit": search_limit,
        "search_step": search_step, "sessions_per_year": sessions_per_year, "core_distances": core_distances,
        "distance_buckets": [list(bucket) for bucket in distance_buckets],
        "vol_reference_distance": vol_reference_distance, "vol_groups": vol_groups, "sharpe_limit": sharpe_limit,
        "sharpe_step": sharpe_step, "block_sessions": block_sessions, "draws": draws, "seed": seed,
    }
    name = store.folder_name(source_run, study_name)
    specs = [_spec(settings, block, level) for block, level in zip(blocks, levels)]
    # the settings guard runs before any row is read, so a mismatch stops the run with nothing written
    store.check_spec(output_dir, evaluation_name, name, [(block, spec["args"]) for block, spec in zip(blocks, specs)])
    prices, sharpe_prices = fit.prices(search_limit, search_step), fit.prices(sharpe_limit, sharpe_step)
    print(f"risk price study {study_name}: evaluation {evaluation_name}, raw source "
          f"{correction_store.raw_source_name(source_run)}, roots {', '.join(roots)}, sample {sample}, cap {cap}; "
          f"power runs {', '.join(power_runs)}; {len(prices)} power and {len(sharpe_prices)} Sharpe prices")
    for block, level, spec in zip(blocks, levels, specs):
        block_started = time.perf_counter()
        print(f"block {block[0]} to {block[1]}: {draws} draws of {block_sessions}-session blocks, bands at {level:.0%}")
        tables = _block_tables(output_dir, roots, block, level, settings, prices, sharpe_prices)
        folder = store.write_block(output_dir, evaluation_name, name, block, tables, spec)
        print(f"wrote {folder}")
        _print_prices(tables[PRICE_FILE])
        _print_densities(tables[PREMIUM_FILE], tables[VARIANCE_FILE], core_distances)
        print(f"block wall time {time.perf_counter() - block_started:.1f} s")
    print(f"done: wall time {time.perf_counter() - started:.1f} s")
