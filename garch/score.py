"""Score the stored benchmark rows block by block: against the raw density on the same rows and against corrections."""
from correction import apply, scoring
from correction import store as correction_store
from datapull import trading_calendar
from evaluation import measures, plots
from evaluation import store as evaluation_store
from garch import rows, store

LISTED_DATES = 10


def _missing_dates_problem(raw_rows, benchmark_rows, label: str) -> list:
    """Trade dates with raw rows and no stored benchmark rows, with what to run."""
    missing = sorted(set(raw_rows["asof_date"]) - set(benchmark_rows["asof_date"]))
    if not missing:
        return []
    listed = ", ".join(day.isoformat() for day in missing[:LISTED_DATES])
    return [f"{label}: {len(missing)} trade date(s) with raw rows have no stored benchmark rows ({listed}); run "
            f"scripts/run_garch.py with HISTORY_START at or before {missing[0]} and HISTORY_END at or after {missing[-1]}"]


def check_stored_rows(raw_rows, benchmark_rows, label: str) -> None:
    """Raise unless the stored benchmark rows hold every raw date, the same keys in order, and only allowed changes."""
    problems = _missing_dates_problem(raw_rows, benchmark_rows, label)
    if not problems:
        problems = [f"{label}: {problem}" for problem in rows.kept_problems(raw_rows, benchmark_rows)]
    if problems:
        raise ValueError("the stored benchmark rows cannot be scored:\n  " + "\n  ".join(problems))


def _results(benchmark_rows, baseline_rows, settings: dict, position_clip: float, raw_name: str, label: str) -> dict:
    """The CSV tables of one block by file name, as a correction block holds them."""
    lines = measures.table(benchmark_rows, settings, position_clip)
    if lines.empty:
        raise ValueError(f"{label} holds {len(benchmark_rows)} rows and no group of {measures.MIN_GROUP_ROWS} or more "
                         f"valued rows in either sample; there is nothing to score")
    return {
        evaluation_store.COVERAGE_FILE: measures.coverage(benchmark_rows), evaluation_store.MEASURES_FILE: lines,
        evaluation_store.BUCKETS_FILE: measures.bucket_shares(benchmark_rows, settings),
        correction_store.BASELINE_FILE: measures.table(baseline_rows, settings, position_clip),
        # log density gain: benchmark minus the raw density on the same rows
        evaluation_store.comparison_file(raw_name): measures.comparison(benchmark_rows, baseline_rows, settings),
    }


def score_block(output_dir, evaluation_name: str, source_run: str, run_name: str, roots: list, block, settings: dict,
                position_clip: float, spec_args: dict, compare_with: list, figures: bool) -> dict:
    """Score one block from the stored rows and write its results through a .part folder; returns the tables."""
    start, end = (trading_calendar.parse_date(day).isoformat() for day in block)
    name, raw_name = store.benchmark_name(source_run, run_name), correction_store.raw_source_name(source_run)
    label = f"{name}, trade dates {start} to {end}"
    raw_rows = evaluation_store.load_rows(output_dir, evaluation_name, raw_name, roots, start, end)
    benchmark_rows = store.load_rows(output_dir, evaluation_name, source_run, run_name, roots, start, end)
    check_stored_rows(raw_rows, benchmark_rows, label)
    results = _results(benchmark_rows, apply.matched_baseline(raw_rows, benchmark_rows), settings, position_clip,
                       raw_name, label)
    # log density gain over a correction: benchmark minus correction, on the rows both hold
    for other in compare_with:
        other_rows = correction_store.load_rows(output_dir, evaluation_name, source_run, other, roots, start, end)
        first, second = apply.matched_pair(benchmark_rows, other_rows)
        results[evaluation_store.comparison_file(correction_store.source_name(source_run, other))] = (
            measures.comparison(first, second, settings))
    folder = evaluation_store.open_block(output_dir, evaluation_name, name, block)
    for file_name, frame in results.items():
        evaluation_store.write_table(folder, file_name, frame)
    args = {**spec_args, **settings, "source": store.BENCHMARK_SOURCE, "baseline": raw_name, "block_start": start,
            "block_end": end, "compared_with": list(compare_with)}
    evaluation_store.write_block_spec(folder, {"method": store.METHOD, "args": args})
    if figures:
        plots.block_figures(results[evaluation_store.MEASURES_FILE], results[evaluation_store.BUCKETS_FILE],
                            results[evaluation_store.COVERAGE_FILE], settings, label, folder)
    final = evaluation_store.close_block(output_dir, evaluation_name, name, block)
    print(f"{label}: wrote {final}")
    return results


def print_block(results: dict, raw_name: str, settings: dict, compared: dict) -> None:
    """The compact table of one block, raw density as baseline, and the headline distances with no strict group."""
    table = scoring.compact_table(results, raw_name, settings["headline_distances"], compared)
    table = table.rename(columns=lambda column: column.replace(" corrected", " benchmark"))
    print(table.to_string(index=False) if not table.empty else "no strict group at a headline distance")
    shown = set(table["distance"]) if not table.empty else set()
    missing = [distance for distance in settings["headline_distances"] if distance not in shown]
    if missing:
        print(f"headline distances with no strict group: {missing}")
