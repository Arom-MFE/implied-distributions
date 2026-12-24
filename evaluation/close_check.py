"""A read-only check of the closes: each source's close against the spot implied by that day's option forwards."""
import numbers
import re
from pathlib import Path

import numpy as np
import pandas as pd

from datapull import trading_calendar
from evaluation import closes, store
from rnd import pipeline
from rnd import store as density_store

CHECKS_FOLDER = "checks"
PART_SUFFIX = ".part"
BASIS_POINTS = 10_000
SLICE_COLUMNS = ["root", "asof_date", "expiration", "status", "forward", "tau_years"]
SPOT_COLUMNS = ["implied_spot", "root_1", "expiration_1", "tau_1", "root_2", "expiration_2", "tau_2"]
TABLE_COLUMNS = [
    "asof_date", "source", "close", "implied_spot", "deviation_bp", "root_1", "expiration_1", "tau_1", "root_2",
    "expiration_2", "tau_2",
]
TOP_PERCENTILE = 99
# gaps between a Yahoo close and a ThetaData close counted in the summary, in index points
GAP_LIMITS = (0.01, 0.5)
LARGEST_GAPS = 5


def table_path(output_dir, index_symbol: str, source_run: str, roots: list) -> Path:
    """<output_dir>/closes/checks/<index>_<density run>_<roots folder>.csv."""
    return closes.folder(output_dir) / CHECKS_FOLDER / f"{index_symbol}_{source_run}_{store.roots_folder(roots)}.csv"


def _check_inputs(source_run, roots, index_symbol, start, end, close_sources, shown_largest) -> list:
    """Raise one ValueError listing every problem with the inputs; returns the sessions from start to end."""
    problems = []
    if not isinstance(source_run, str) or not re.fullmatch(store.NAME_PATTERN, source_run):
        problems.append(f"source_run must be lowercase letters, digits and underscores, got {source_run!r}")
    problems += store.roots_problems(roots, index_symbol) + closes.source_problems(close_sources, index_symbol)
    sessions = []
    try:
        sessions = trading_calendar.sessions_between(start, end)
    except ValueError as error:
        problems.append(f"START and END: {error}")
    else:
        if not sessions:
            problems.append(f"no NYSE session from START {start} to END {end}")
    if isinstance(shown_largest, bool) or not isinstance(shown_largest, numbers.Integral) or shown_largest < 1:
        problems.append(f"shown_largest must be an int of at least 1, got {shown_largest!r}")
    if problems:
        raise ValueError("close check settings have problems:\n  " + "\n  ".join(problems))
    return sessions


def implied_spots(output_dir, source_run: str, roots: list, start, end) -> pd.DataFrame:
    """The implied spot of each trade date with the two expiries behind it, indexed by asof_date."""
    frames = [density_store.load_slices(output_dir, source_run, root, start, end, columns=SLICE_COLUMNS)
              for root in roots]
    frames = [frame for frame in frames if len(frame)]
    if not frames:
        raise ValueError(f"run {source_run} holds no slices rows for {', '.join(roots)} from {start} to {end}")
    slices = pd.concat(frames, ignore_index=True)
    forward, tau = slices["forward"].to_numpy(dtype=float), slices["tau_years"].to_numpy(dtype=float)
    usable = (slices["status"] == pipeline.OK).to_numpy() & np.isfinite(forward) & (forward > 0) & np.isfinite(tau)
    usable &= tau > 0
    ordered = slices[usable].sort_values(["asof_date", "tau_years"], kind="stable")
    rank = ordered.groupby("asof_date").cumcount()
    second = ordered[rank == 1].set_index("asof_date")
    first = ordered[rank == 0].set_index("asof_date").loc[second.index]
    tied = (second["tau_years"] <= first["tau_years"]).to_numpy()
    if tied.any():
        raise ValueError(f"the two nearest expiries share tau_years on {list(second.index[tied])}; no slope to extend")
    tau_1, tau_2 = first["tau_years"], second["tau_years"]
    log_forward_1, log_forward_2 = np.log(first["forward"]), np.log(second["forward"])
    # implied spot: the log forward extended linearly in tau to tau 0
    log_spot = log_forward_1 - tau_1 * (log_forward_2 - log_forward_1) / (tau_2 - tau_1)
    return pd.DataFrame({
        "implied_spot": np.exp(log_spot), "root_1": first["root"], "expiration_1": first["expiration"], "tau_1": tau_1,
        "root_2": second["root"], "expiration_2": second["expiration"], "tau_2": tau_2,
    }, index=second.index)[SPOT_COLUMNS]


def check_table(data_dir, close_sources: list, start, end, spots) -> pd.DataFrame:
    """One row per trade date and source with a close: the close, the implied spot, and the gap in basis points."""
    parts = []
    for source in close_sources:
        read = closes.read_closes(data_dir, source, start, end)
        joined = read[["asof_date", "close"]].join(spots, on="asof_date")
        joined.insert(1, "source", closes.source_text(source))
        # deviation = log of close over implied spot, in basis points
        joined["deviation_bp"] = BASIS_POINTS * np.log(joined["close"].to_numpy(dtype=float)
                                                       / joined["implied_spot"].to_numpy(dtype=float))
        parts.append(joined[TABLE_COLUMNS])
    parts = [part for part in parts if len(part)]
    if not parts:
        raise ValueError(f"no close source holds a close from {start} to {end}")
    table = pd.concat(parts, ignore_index=True)
    return table.sort_values("asof_date", kind="stable").reset_index(drop=True)


def _write(table, file_path: Path) -> None:
    """Write the table as CSV through a .part file, replacing an earlier one."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    part = file_path.with_name(file_path.name + PART_SUFFIX)
    table.to_csv(part, index=False)
    part.replace(file_path)


def _year_lines(table) -> pd.DataFrame:
    """Per source and calendar year: sessions with a close, with an implied spot too, and the spread of |deviation|."""
    lines = []
    for (source, year), group in table.groupby(["source", table["asof_date"].map(lambda day: day.year)], sort=False):
        with_spot = group[group["implied_spot"].notna()]
        size = with_spot["deviation_bp"].abs()
        largest = size.idxmax() if len(size) else None
        lines.append({
            "source": source, "year": year, "closes": len(group), "with implied spot": len(with_spot),
            "median |bp|": size.median(), f"{TOP_PERCENTILE}% |bp|": size.quantile(TOP_PERCENTILE / 100),
            "largest |bp|": size.max(), "on": with_spot.loc[largest, "asof_date"] if largest is not None else None,
        })
    return pd.DataFrame(lines)


def _largest_lines(table, shown: int, close_sources: list) -> pd.DataFrame:
    """The shown largest |deviation_bp| of each source, sources in listed order, with date, close and implied spot."""
    with_spot = table[table["implied_spot"].notna()]
    ranked = with_spot.loc[with_spot["deviation_bp"].abs().sort_values(ascending=False, kind="stable").index]
    columns = ["source", "asof_date", "close", "implied_spot", "deviation_bp"]
    parts = [ranked[ranked["source"] == closes.source_text(source)].head(shown) for source in close_sources]
    return pd.concat(parts)[columns]


def _yahoo_gap_text(table, close_sources: list) -> str:
    """Yahoo against the first listed ThetaData source with a close on the same day: count, median, counts, largest."""
    yahoo = [closes.source_text(source) for source in close_sources if source[0] == closes.YAHOO]
    thetadata = [closes.source_text(source) for source in close_sources if source[0] != closes.YAHOO]
    if not yahoo or not thetadata:
        return "no Yahoo and ThetaData sources to compare"
    by_source = {text: table[table["source"] == text].set_index("asof_date")["close"] for text in thetadata}
    yahoo_closes = table[table["source"] == yahoo[0]].set_index("asof_date")["close"]
    pairs = []
    for day, yahoo_close in yahoo_closes.items():
        # ThetaData taken in the listed order
        listed = [(text, by_source[text][day]) for text in thetadata if day in by_source[text].index]
        if listed:
            pairs.append({"asof_date": day, "thetadata": listed[0][0], "thetadata_close": listed[0][1],
                          "yahoo_close": yahoo_close, "gap": yahoo_close - listed[0][1]})
    if not pairs:
        return f"no day with both a {yahoo[0]} close and a ThetaData close"
    gaps = pd.DataFrame(pairs)
    size = gaps["gap"].abs()
    counts = ", ".join(f"above {limit} points {int((size > limit).sum())}" for limit in GAP_LIMITS)
    largest = gaps.loc[size.sort_values(ascending=False, kind="stable").index[:LARGEST_GAPS]]
    return (f"{yahoo[0]} against ThetaData on {len(gaps)} days with both: median |gap| {size.median():.4f} points, "
            f"{counts}; largest:\n{largest.to_string(index=False)}")


def run(data_dir, output_dir, source_run: str, roots: list, index_symbol: str, start, end, close_sources: list,
        shown_largest: int) -> pd.DataFrame:
    """Compare every source's close with the implied spot, write the table and print its summary; returns the table."""
    sessions = _check_inputs(source_run, roots, index_symbol, start, end, close_sources, shown_largest)
    ordered = store.table_order(roots)
    if ordered != roots:
        print(f"roots put in table order: {', '.join(ordered)}")
    print(f"close check {index_symbol}: density run {source_run}, roots {', '.join(ordered)}, "
          f"{sessions[0].date} to {sessions[-1].date}, {len(sessions)} session(s)")
    spots = implied_spots(output_dir, source_run, ordered, start, end)
    table = check_table(data_dir, close_sources, start, end, spots)
    file_path = table_path(output_dir, index_symbol, source_run, ordered)
    _write(table, file_path)
    print(f"wrote {file_path}: {len(table)} rows; implied spot on {len(spots)} of {len(sessions)} sessions")
    with pd.option_context("display.width", 200, "display.max_columns", 20, "display.float_format", "{:.4f}".format):
        print("per source and year, |deviation| in basis points:")
        print(_year_lines(table).to_string(index=False))
        print(f"largest {shown_largest} |deviation| per source:")
        print(_largest_lines(table, shown_largest, close_sources).to_string(index=False))
        print(_yahoo_gap_text(table, close_sources))
    missing = [session.date for session in sessions if session.date not in spots.index]
    print(f"sessions with no implied spot: {len(missing)}" + (": " + ", ".join(map(str, missing)) if missing else ""))
    return table
