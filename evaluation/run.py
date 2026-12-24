"""Store the closes, place each expiry's close inside its fitted and lognormal densities, then score each block."""
import collections
import numbers
import re
import time

import pandas as pd

from datapull import show_inventory, trading_calendar
from evaluation import closes, measures, plots, rows, sample, store
from rnd import pipeline
from rnd import store as density_store

FLAG_COUNTS = ("has_close", "passes_screen", "within_horizon", "in_extended", "in_strict")
BLOCK_METHOD = "evaluation.run.run"
SHOWN_MEASURES = ("centre", "width")


def _problem(check, *args) -> list:
    """The message of the ValueError check raises, as a one-item list; empty when it passes."""
    try:
        check(*args)
    except ValueError as error:
        return [str(error).replace("\n", "\n  ")]
    return []


def _name_problems(evaluation_name, source_run, closes_name) -> list:
    """Problems with the evaluation name, the density run and the closes set name."""
    problems = []
    for label, value in (("evaluation_name", evaluation_name), ("source_run", source_run)):
        if not isinstance(value, str) or not re.fullmatch(store.NAME_PATTERN, value):
            problems.append(f"{label} must be lowercase letters, digits and underscores, got {value!r}")
    return problems + closes.name_problems(closes_name)


def _is_date_text(value) -> bool:
    """True for a real calendar date written as YYYY-MM-DD."""
    if not isinstance(value, str) or re.fullmatch(sample.DATE_PATTERN, value) is None:
        return False
    return not _problem(trading_calendar.parse_date, value)


def _is_pair_of_dates(block) -> bool:
    """True for a tuple or list of two YYYY-MM-DD texts."""
    return isinstance(block, (tuple, list)) and len(block) == 2 and all(_is_date_text(day) for day in block)


def _block_problem(block, history_start, history_end) -> list:
    """Problems with one block: not a pair of dates, start after end, outside the history range, no session."""
    if not _is_pair_of_dates(block):
        return [f"block {block!r} must be a pair of 'YYYY-MM-DD' texts"]
    start, end = (trading_calendar.parse_date(day) for day in block)
    if start > end:
        return [f"block {block!r}: start is after end"]
    problems = []
    # a history range that does not parse is reported on its own, so only a readable one is compared
    if all(not _problem(trading_calendar.parse_date, day) for day in (history_start, history_end)):
        first, last = trading_calendar.parse_date(history_start), trading_calendar.parse_date(history_end)
        if start < first or end > last:
            problems.append(f"block {block!r} lies outside the history range {first} to {last}")
    try:
        if not trading_calendar.sessions_between(start, end):
            problems.append(f"block {block!r} holds no NYSE session")
    except ValueError as error:
        problems.append(f"block {block!r}: {error}")
    return problems


def _block_problems(blocks, history_start, history_end) -> list:
    """Problems with blocks: not a non-empty list, a block with a problem, a block given more than once."""
    if not isinstance(blocks, list) or not blocks:
        return [f"blocks must be a non-empty list of (start, end) pairs, got {blocks!r}"]
    problems = [problem for block in blocks for problem in _block_problem(block, history_start, history_end)]
    pairs = [tuple(trading_calendar.parse_date(day) for day in block) for block in blocks if _is_pair_of_dates(block)]
    repeated = [f"{start} to {end}" for (start, end), count in collections.Counter(pairs).items() if count > 1]
    return problems + ([f"blocks given more than once: {', '.join(repeated)}"] if repeated else [])


def _check_inputs(evaluation_name, source_run, roots, index_symbol, history_start, history_end, closes_name,
                  close_sources, excluded_closes, rules, position_clip, blocks, measure_settings, figures) -> list:
    """Raise one ValueError listing every problem with the inputs; returns the sessions of the history range."""
    problems = _name_problems(evaluation_name, source_run, closes_name) + store.roots_problems(roots, index_symbol)
    problems += closes.source_problems(close_sources, index_symbol) + closes.excluded_problems(excluded_closes)
    if not isinstance(index_symbol, str) or not index_symbol:
        problems.append(f"index_symbol must be non-empty text, got {index_symbol!r}")
    problems += _problem(sample.validate_rules, rules)
    problems += _problem(measures.validate_settings, measure_settings)
    sessions = []
    try:
        sessions = trading_calendar.sessions_between(history_start, history_end)
    except ValueError as error:
        problems.append(f"HISTORY_START and HISTORY_END: {error}")
    else:
        if not sessions:
            problems.append(f"no NYSE session from HISTORY_START {history_start} to HISTORY_END {history_end}")
    if isinstance(position_clip, bool) or not isinstance(position_clip, numbers.Real) or not 0 < position_clip < 0.5:
        problems.append(f"position_clip must be a number strictly between 0 and 0.5, got {position_clip!r}")
    problems += _block_problems(blocks, history_start, history_end)
    if not isinstance(figures, bool):
        problems.append(f"figures must be True or False, got {figures!r}")
    if problems:
        raise ValueError("evaluation settings have problems:\n  " + "\n  ".join(problems))
    return sessions


def _spec_args(source_run: str, source: str, roots: list, index_symbol: str, closes_name: str, rules: dict,
               position_clip: float) -> dict:
    """What a row table depends on, saved with it; the history range is left out so it can move."""
    args = {"source_run": source_run, "source": source, "roots": roots, "index_symbol": index_symbol,
            "closes": closes_name, **rules}
    args["excluded_sessions"] = sorted(rules["excluded_sessions"])
    args["position_clip"] = position_clip
    return args


def _flag_counts(table) -> dict:
    """Rows, status ok and each sample flag counted over one row table."""
    counts = {"rows": len(table), "ok": int((table["status"] == pipeline.OK).sum())}
    counts.update({flag: int(table[flag].sum()) for flag in FLAG_COUNTS})
    return counts


def _excluded_line(slices, rules: dict) -> str:
    """Each excluded trade date with its root and that root's ok rows over its rows on that date."""
    parts = []
    for root, day in sorted(sample.excluded_sessions(slices, rules), key=lambda pair: (pair[1], pair[0])):
        status = slices.loc[(slices["asof_date"] == day) & (slices["root"] == root), "status"]
        if status.empty:
            # a date listed by hand covers every root; a root with no rows that day has nothing to leave out
            continue
        parts.append(f"{day} {root} ok {int((status == pipeline.OK).sum())} of {len(status)}")
    return "excluded sessions: " + (", ".join(parts) or "none")


def _build_and_write(output_dir, evaluation_name, source_run, roots, slices, stored_closes, source, rules,
                     position_clip):
    """Build one source's row table, write it and print one line; returns its counts, flag counts and the table."""
    table = rows.build(slices, stored_closes, source, rules, position_clip)
    name = store.source_name(source_run, source)
    sessions_written = store.write_rows(output_dir, evaluation_name, name, roots, table)
    counts = {"sessions": sessions_written, "rows": len(table), **rows.clip_counts(table, position_clip)}
    print(
        f"{source} ({name}): wrote {counts['sessions']} sessions, {counts['rows']} rows; "
        f"u past the clip {counts['clipped']}, scored rows with no log_density {counts['missing log_density']}"
    )
    return counts, _flag_counts(table), table


def _block_record(evaluation_name, source_run, roots, index_symbol, closes_name, history_start, history_end, rules,
                  position_clip, measure_settings) -> dict:
    """What every block's results depend on apart from the source and the block; saved in each _spec.json."""
    record = {
        "evaluation_name": evaluation_name, "source_run": source_run, "roots": roots, "index_symbol": index_symbol,
        "closes": closes_name,
        "history_start": trading_calendar.parse_date(history_start).isoformat(),
        "history_end": trading_calendar.parse_date(history_end).isoformat(),
        **rules, "position_clip": position_clip, **measure_settings,
    }
    record["excluded_sessions"] = sorted(rules["excluded_sessions"])
    return record


def _block_rows(table, block):
    """Rows whose asof_date lies inside block, both ends included."""
    start, end = (trading_calendar.parse_date(day) for day in block)
    inside = (table["asof_date"] >= start) & (table["asof_date"] <= end)
    return table[inside].reset_index(drop=True)


def _block_results(block_rows, lognormal_rows, source: str, source_run: str, settings: dict, position_clip: float,
                   label: str) -> dict:
    """The CSV tables of one block and source by file name; raise when the block holds no group to score."""
    lines = measures.table(block_rows, settings, position_clip)
    if lines.empty:
        raise ValueError(
            f"{label} holds {len(block_rows)} rows and no group of {measures.MIN_GROUP_ROWS} or more rows in "
            f"either sample; there is nothing to score"
        )
    results = {
        store.COVERAGE_FILE: measures.coverage(block_rows), store.MEASURES_FILE: lines,
        store.BUCKETS_FILE: measures.bucket_shares(block_rows, settings),
    }
    if source == rows.FITTED:
        other_name = store.source_name(source_run, rows.LOGNORMAL)
        results[store.comparison_file(other_name)] = measures.comparison(block_rows, lognormal_rows, settings)
    return results


def _with_band(line) -> str:
    """An estimate and its band as text."""
    return f"{line['estimate']:.3f} [{line['band_low']:.3f}, {line['band_high']:.3f}]"


def _compact_table(lines, settings: dict) -> pd.DataFrame:
    """Strict sample, split all, headline distances: rows, effective and no-overlap rows, and three estimates."""
    shown_measures = (*SHOWN_MEASURES, measures.share_names(settings["tail_sizes"][0])[2])
    strict = lines[(lines["sample"] == measures.STRICT) & (lines["split"] == measures.ALL)
                   & lines["distance"].isin(settings["headline_distances"])]
    shown = []
    for distance, group in strict.groupby("distance"):
        by_measure = group.set_index("measure")
        centre = by_measure.loc["centre"]
        shown.append({
            "distance": distance, "rows": centre["rows"], "effective_rows": f"{centre['effective_rows']:.1f}",
            "no_overlap_rows": centre["no_overlap_rows"],
            **{measure: _with_band(by_measure.loc[measure]) for measure in shown_measures},
        })
    return pd.DataFrame(shown)


def _print_block(label: str, folder, block_rows, lines, settings: dict) -> None:
    """The block's folder, its compact table, headline distances with no group, and rows left out of a gap."""
    print(f"{label}: wrote {folder}")
    table = _compact_table(lines, settings)
    print(table.to_string(index=False) if not table.empty else "no strict group at a headline distance")
    shown = set(table["distance"]) if not table.empty else set()
    missing = [distance for distance in settings["headline_distances"] if distance not in shown]
    if missing:
        print(f"headline distances with no strict group, so no chart: {missing}")
    left_out = {key: count for key, count in measures.gap_rows_left_out(block_rows).items() if count}
    if left_out:
        print("rows left out of a gap measure: " + ", ".join(f"{key} {count}" for key, count in left_out.items()))


def _score_block(output_dir, built: dict, block, source: str, record: dict, settings: dict, position_clip: float,
                 figures: bool) -> None:
    """Score one block of one source, write its folder through a .part folder and print its compact table."""
    name = store.source_name(record["source_run"], source)
    start, end = (trading_calendar.parse_date(day).isoformat() for day in block)
    label = f"{source} ({name}), trade dates {start} to {end}"
    block_rows = _block_rows(built[source], block)
    results = _block_results(block_rows, _block_rows(built[rows.LOGNORMAL], block), source, record["source_run"],
                             settings, position_clip, label)
    folder = store.open_block(output_dir, record["evaluation_name"], name, block)
    for file_name, frame in results.items():
        store.write_table(folder, file_name, frame)
    spec = {"method": BLOCK_METHOD, "args": {**record, "source": source, "block_start": start, "block_end": end}}
    store.write_block_spec(folder, spec)
    if figures:
        plots.block_figures(results[store.MEASURES_FILE], results[store.BUCKETS_FILE], results[store.COVERAGE_FILE],
                            settings, f"{name}, trade dates {start} to {end}", folder)
    final = store.close_block(output_dir, record["evaluation_name"], name, block)
    _print_block(label, final, block_rows, results[store.MEASURES_FILE], settings)


def _guard_settings(output_dir, evaluation_name, source_run, roots, index_symbol, closes_name, close_sources,
                    excluded_closes, spec_args: dict) -> None:
    """Raise listing every stored spec, of the closes set or of a source's rows, that differs from these settings."""
    problems = store.spec_problem(closes.folder(output_dir), closes.ASSET, index_symbol, closes_name,
                                  closes.set_spec(close_sources, excluded_closes))
    for source, args in spec_args.items():
        problems += store.rules_problem(output_dir, evaluation_name, store.source_name(source_run, source), roots, args)
    if problems:
        listed = "\n  ".join(problem.replace("\n", "\n  ") for problem in problems)
        raise ValueError(f"stored settings differ; use a new EVALUATION_NAME or CLOSES_NAME for these settings:\n"
                         f"  {listed}")


def _load_slices(output_dir, source_run: str, roots: list, history_start, history_end) -> pd.DataFrame:
    """The slices of every root in the history range, stacked and sorted by trade date; raise when there are none."""
    frames = []
    for root in roots:
        frame = density_store.load_slices(output_dir, source_run, root, history_start, history_end,
                                          columns=rows.slice_columns())
        span = f", trade dates {frame['asof_date'].min()} to {frame['asof_date'].max()}" if len(frame) else ""
        print(f"slices {root}: {len(frame)} rows{span}")
        if len(frame):
            frames.append(frame)
    if not frames:
        raise ValueError(f"run {source_run} holds no slices rows for {', '.join(roots)} from {history_start} to "
                         f"{history_end}")
    # a stable sort on the trade date alone keeps each root's stored order, so one root keeps its order
    return pd.concat(frames, ignore_index=True).sort_values("asof_date", kind="stable").reset_index(drop=True)


def run(data_dir, output_dir, evaluation_name: str, source_run: str, roots: list, index_symbol: str, history_start,
        history_end, closes_name: str, close_sources: list, excluded_closes: list, rules: dict, position_clip: float,
        blocks: list, measure_settings: dict, figures: bool) -> dict:
    """Store missing closes, build and store both row tables, then score each block of trade dates for each source."""
    started = time.perf_counter()
    sessions = _check_inputs(evaluation_name, source_run, roots, index_symbol, history_start, history_end, closes_name,
                             close_sources, excluded_closes, rules, position_clip, blocks, measure_settings, figures)
    ordered = store.table_order(roots)
    if ordered != roots:
        print(f"roots put in table order: {', '.join(ordered)}")
    print(
        f"evaluation {evaluation_name}: density run {source_run}, roots {', '.join(ordered)} (folder "
        f"{store.roots_folder(ordered)}), index {index_symbol}, closes set {closes_name}; "
        f"sessions {sessions[0].date} to {sessions[-1].date}, {len(sessions)} session(s)"
    )
    # every guard runs before anything is computed or written, so a mismatch stops the run with nothing written
    store.check_one_roots_set(output_dir, evaluation_name, ordered)
    spec_args = {source: _spec_args(source_run, source, ordered, index_symbol, closes_name, rules, position_clip)
                 for source in rows.SOURCES}
    _guard_settings(output_dir, evaluation_name, source_run, ordered, index_symbol, closes_name, close_sources,
                    excluded_closes, spec_args)
    closes.ensure_set(output_dir, index_symbol, closes_name, close_sources, excluded_closes)
    for source, args in spec_args.items():
        store.ensure_rules(output_dir, evaluation_name, store.source_name(source_run, source), ordered, args)
    closes.add_missing(data_dir, output_dir, index_symbol, closes_name, close_sources, excluded_closes, history_start,
                       history_end)
    stored_closes = closes.load(output_dir, index_symbol, closes_name, history_start, history_end)
    by_source = closes.counts_by_source(output_dir, index_symbol, closes_name, history_start, history_end)
    print(f"stored closes {history_start} to {history_end} by source: "
          + (", ".join(f"{source} {count}" for source, count in by_source.items()) or "none"))
    slices = _load_slices(output_dir, source_run, ordered, history_start, history_end)
    counts, built = {}, {}
    for source in rows.SOURCES:
        source_counts, flag_counts, built[source] = _build_and_write(output_dir, evaluation_name, source_run, ordered,
                                                                     slices, stored_closes, source, rules,
                                                                     position_clip)
        counts.update({f"{source} {label}": value for label, value in source_counts.items()})
    # the flags do not depend on the source, so the last table's counts stand for both
    counts.update(flag_counts)
    print(", ".join(f"{label} {value}" for label, value in flag_counts.items()))
    print(_excluded_line(slices, rules))
    record = _block_record(evaluation_name, source_run, ordered, index_symbol, closes_name, history_start, history_end,
                           rules, position_clip, measure_settings)
    for block in blocks:
        for source in rows.SOURCES:
            _score_block(output_dir, built, block, source, record, measure_settings, position_clip, figures)
    print(f"done: wall time {time.perf_counter() - started:.1f} s")
    show_inventory(closes.folder(output_dir))
    for source in rows.SOURCES:
        show_inventory(store.source_folder(output_dir, evaluation_name, store.source_name(source_run, source)))
    return counts
