"""Tables and figures of several sources side by side: the raw density, corrections and benchmarks, from stored blocks.

Every table function has a twin ending in _values that returns the numbers behind the table, unrounded.
"""
import contextlib
import io
import math
import textwrap

import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator

from correction import density, power, store
from correction.methods import METHODS
from evaluation import gap_curve
from evaluation import measures
from evaluation import store as evaluation_store
from review import regression
from rnd import store as rnd_store
from rnd.plots import DENSITY_POINTS, DENSITY_RANGE

# key of the raw density in the mapping sources returns; with CORRECTION and BENCHMARK also the kind of each source
RAW = "raw"
CORRECTION = "correction"
BENCHMARK = "benchmark"

# measure names as stored, and the log score gain, which lives in the comparison files
CENTRE = "centre"
WIDTH = "width"
INSIDE = "share_inside_90"
GAP_FORWARD = "gap_forward"
GAP_SPOT = "gap_spot"
GAIN = "gain"
LABELS = {CENTRE: "Centre", WIDTH: "Width", INSIDE: "Inside 90%", GAP_FORWARD: "Below-forward gap",
          GAP_SPOT: "Below-spot gap", GAIN: "Log score gain"}
UNITS = {CENTRE: "unitless", WIDTH: "unitless", INSIDE: "share", GAP_FORWARD: "share", GAP_SPOT: "share",
         GAIN: "unitless"}
# the measures of each table and figure
ACCURACY_MEASURES = (CENTRE, WIDTH, INSIDE, GAP_FORWARD, GAP_SPOT)
SHORT_MEASURES = (CENTRE, WIDTH, GAP_FORWARD, GAP_SPOT)
CURVE_MEASURES = (CENTRE, WIDTH, INSIDE, GAP_FORWARD)
PAIR_MEASURES = (CENTRE, WIDTH, GAP_FORWARD)
SPLIT_MEASURES = (CENTRE, WIDTH)
SCORE_MEASURES = (CENTRE, WIDTH, GAP_FORWARD, GAP_SPOT)
SPLIT_LABELS = {measures.NO_CLOSED_DAYS: "No closed day", measures.CLOSED_DAYS_INSIDE: "Closed days inside"}
ROWS_LABEL = "Rows"
DISTANCES_LABEL = "Distances"
DISTANCE_INDEX = "Distance (trading days)"
SPLIT_INDEX = "Closed days"
SOURCE_INDEX = "Density"
BLOCK_INDEX = "Measure"
CORRECTION_INDEX = "Correction"
# words of a caption or note by the kinds of source it speaks of besides the raw density: corrections only, one
# benchmark, or corrections and a benchmark
CORRECTION_WORDS = {
    "subject": "each correction", "rows": "the rows it corrects", "verb": "correct", "verbs": "corrects",
    "that": "the correction", "adjective": "corrected", "lines": "one line per correction", "index": CORRECTION_INDEX,
    "heading": "Corrections and comparisons", "none": "No correction has fewer rows",
    "densities": "Raw and corrected densities",
}
BENCHMARK_WORDS = {
    "subject": "the benchmark", "rows": "the rows it values", "verb": "value", "verbs": "values",
    "that": "the benchmark", "adjective": "benchmark", "lines": "one line for the benchmark", "index": "Benchmark",
    "heading": "Benchmark and comparisons", "none": "The benchmark has no fewer rows",
    "densities": "Raw and benchmark densities",
}
BOTH_WORDS = {
    "subject": "each correction or benchmark", "rows": "the rows it corrects or values", "verb": "correct or value",
    "verbs": "corrects or values", "that": "that density", "adjective": "corrected or benchmark",
    "lines": "one line per correction or benchmark", "index": "Correction or benchmark",
    "heading": "Corrections, benchmark and comparisons", "none": "No correction or benchmark has fewer rows",
    "densities": "Raw, corrected and benchmark densities",
}

# the numbers behind one table cell; a cell shows a count, or an estimate with or without its band
COUNT = "count"
ESTIMATE = "estimate"
LOW = "band_low"
HIGH = "band_high"
# True when the band leaves out the right value, or 0 for a gain
MISSES = "misses"
PARTS = (COUNT, ESTIMATE, LOW, HIGH, MISSES)

# one colour and line style per source, in every figure: the raw density first, then the corrections in order
RAW_STYLE = {"color": "#0b0b0b", "linestyle": "solid"}
CORRECTION_STYLES = (
    {"color": "#2a78d6", "linestyle": "dashed"},
    {"color": "#eb6834", "linestyle": "dashdot"},
    {"color": "#1baf7a", "linestyle": "dotted"},
    {"color": "#a47d00", "linestyle": (0, (8, 3))},
    # loose dash and dot; short even dashes; sparse dots
    {"color": "#6a4ce2", "linestyle": (0, (3, 4, 1, 4))},
    {"color": "#d93a3b", "linestyle": (0, (2, 2))},
    {"color": "#0b7fa3", "linestyle": (0, (1, 4))},
)
# a benchmark always takes its own style, used by no other source, so it looks the same whatever else is loaded;
# the line is dash, dot, dot
BENCHMARK_STYLES = (
    {"color": "#b8329e", "linestyle": (0, (6, 2, 1, 2, 1, 2))},
)
# fixed y limits per measure, so figures compare by eye; every estimate line must lie inside them, a band may not
Y_LIMITS = {CENTRE: (-0.6, 0.9), WIDTH: (0.4, 2.0), INSIDE: (0.7, 1.0), GAP_FORWARD: (-0.35, 0.2), GAIN: (-0.3, 0.3)}

# figures
ONE_PANEL_SIZE_INCHES = (10, 6.2)
FOUR_PANEL_SIZE_INCHES = (12, 9.6)
DENSITY_SIZE_INCHES = (11, 6.6)
LINE_WIDTH = 1.8
GUIDE_WIDTH = 1.0
GRID_WIDTH = 0.6
BAND_ALPHA = 0.18
BAR_WIDTH = 0.8
# bars keep the source's colour but lighter, so the dashed line on top of them stays visible
BAR_ALPHA = 0.55
LEGEND_COLUMNS = 4
TITLE_SIZE = 13
NOTE_SIZE = 9.5
# a note line holds about this many characters per inch of figure width at NOTE_SIZE
NOTE_CHARACTERS_PER_INCH = 14
TEXT_COLOR = "#0b0b0b"
GUIDE_COLOR = "#52514e"
GRID_COLOR = "#e4e3df"
X_LABEL = "distance (trading days, log scale)"
RIGHT_LABEL = "right value"
NO_GAIN_LABEL = "0: no gain"
# the three levels marked on a density, each a thin grey line with its own style
LEVEL_STYLES = {"forward": "dashed", "spot": "dotted", "close": "solid"}

# bucket figures: one y axis for every panel of every bucket figure, holding every stored bar of both windows
# with room above the tallest for the row count
BUCKET_Y_LIMIT = 0.30
BUCKET_Y_STEP = 0.1
BUCKET_X_TICKS = (0, 0.5, 1)
BUCKET_WIDTH_INCHES = 14
BUCKET_ROW_INCHES = 1.7
# room for the title, the column titles and the x axis under the panels
BUCKET_FRAME_INCHES = 1.1
# the footer under the panels: one legend line, then the note at NOTE_SIZE
BUCKET_LEGEND_INCHES = 0.4
NOTE_LINE_INCHES = 0.17
COUNT_SIZE = 8
# where the row count sits inside a panel, in panel fractions from its lower left corner
COUNT_POSITION = (0.04, 0.95)
BUCKET_X_LABEL = "position of the close u, low outcomes on the left"
BUCKET_Y_LABEL = "Share of closes (share)"

# gap curve figures, the continuous version of the bucket figures: panels per row, and the size of a row
GAP_CURVE_COLUMNS = 4
GAP_CURVE_WIDTH_INCHES = 14
GAP_CURVE_ROW_INCHES = 3.0
# values of x the curve is drawn at; the largest gap is exact, never read off these
GAP_CURVE_POINTS = 2001
GAP_CURVE_X_TICKS = (0, 0.25, 0.5, 0.75, 1)
# y limits are set per panel, as effective rows differ about a hundredfold across distances; the margin leaves
# room above the largest of the curves and the whole-curve range, clear of the row count
GAP_CURVE_Y_MARGIN = 1.3
# y ticks: a step of at least a third of the limit, from steps no more than 1.5 apart, so it stays under half the
# limit and a panel always shows five ticks, 0 and two on each side
GAP_CURVE_Y_BINS = 6
GAP_CURVE_Y_STEPS = (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10)
GAP_CURVE_X_LABEL = "x, low outcomes on the left"
GAP_CURVE_Y_LABEL = "Gap: share with u at most x, minus x (share)"
# the two ranges a right density's curve stays inside, named with the confidence level
GAP_CURVE_POINT_LABEL = "{level} range at each x"
GAP_CURVE_WHOLE_LABEL = "{level} range for the whole curve"
# lines of the gap curve table after the rows
GAP_CURVE_EDGE_LABEL = "x = {edge:g}"
GAP_CURVE_LARGEST_LABEL = "Largest gap"
GAP_CURVE_RANGE_LABEL = "Whole-curve range"
# columns read from the stored rows, besides the sample flag and u
GAP_CURVE_ROW_COLUMNS = ["root", "asof_date", "expiration", "sessions_to_expiry"]

# tables
DECIMALS = 3
LEVEL_DECIMALS = 1
PRICE_DECIMALS = 2
# stored prices of risk are grid values with float tails, such as 6.8500000000000005
PRICE_OF_RISK_DECIMALS = 2
MISS_COLOR = "#f6d0b5"
# a shaded cell sets its text colour with its background, so it stays readable on a dark notebook theme
MISS_SHADE = f"background-color: {MISS_COLOR}; color: {TEXT_COLOR}; font-weight: bold"
# a shaded cell also ends in this mark, so the reading survives where the shading is not shown
MISS_MARK = " *"
CAPTION_STYLE = [{"selector": "caption", "props": "caption-side: top; text-align: left; padding-bottom: 6px"}]

# the expiry of the density section
CASE_COLUMNS = ["Trade date", "Expiration", "Distance (trading days)", "Calendar days", "Forward", "Spot", "Close"]
PARAM_LABELS = {"shape_low": "Low-end shape a", "shape_high": "High-end shape b", "shift": "Shift",
                "stretch": "Stretch", "price_of_risk": "Price of risk",
                "log_cap": "Cap (log return over the forward)", "log_normaliser": "Log normaliser"}
FIT_DATE_COLUMN = "Fit date in force"
PERSISTENCE_COLUMN = "Persistence"
VOLATILITY_COLUMN = "Next-session volatility (% per session)"
CHANCE_COLUMNS = {"q_forward": "Chance below the forward", "q_spot": "Chance below the spot"}
POINT_COLUMNS = {"quantile_05": "5% point", "median": "50% point", "quantile_95": "95% point"}
POSITION_COLUMN = "Position of the close"
LOG_DENSITY_COLUMN = "Log density at the close"
DENSITY_GAIN_COLUMN = "Gain over raw"
GUARDED_COLUMNS = ("q_forward", "q_spot", "u", "log_density")
# the strikes of the density panel the density run draws, so its figures and these cover the same range
GRID_POINTS = DENSITY_POINTS


def _window_text(spec: dict) -> str:
    """The block of a source as 'start to end'."""
    return f"{spec['block_start']} to {spec['block_end']}"


def _level_text(spec: dict) -> str:
    """The confidence level of a block as percent text, e.g. 95%."""
    return f"{spec['confidence_level']:.0%}"


def _check_same_settings(entries: list) -> None:
    """Raise unless every source was scored with the same measure settings and position clip."""
    keys = [*measures.SETTING_KEYS, "position_clip"]
    first = entries[0]
    for entry in entries[1:]:
        differ = [key for key in keys if entry["spec"].get(key) != first["spec"].get(key)]
        if differ:
            raise ValueError(f"{entry['name']} and {first['name']} were scored with different settings in {differ}; "
                             f"their bands cannot sit side by side")


def _source(name: str, style: dict, kind: str, results: dict, baseline=None, gain=None, against=None) -> dict:
    """One source: name, style, kind, block spec, measures, bucket shares; baseline, gain and comparisons if held."""
    return {"name": name, "style": style, "kind": kind, "spec": results["spec"], "lines": results["measures"],
            "buckets": results["bucket_shares"], "baseline": baseline, "gain": gain, "against": against or {}}


def raw_source(output_dir, evaluation_name: str, source_run: str, window, name: str) -> dict:
    """The raw density's stored block for window, as a source."""
    results = evaluation_store.load_block(output_dir, evaluation_name, store.raw_source_name(source_run), window)
    return _source(name, RAW_STYLE, RAW, results)


def _against_corrections(output_dir, evaluation_name: str, source_run: str, run_name: str, window,
                         corrections: dict) -> dict:
    """The stored comparisons of a benchmark's block against each correction, keyed by correction name."""
    folder = evaluation_store.block_folder(output_dir, evaluation_name, store.source_name(source_run, run_name), window)
    against = {}
    for correction_name in corrections:
        file_path = folder / evaluation_store.comparison_file(store.source_name(source_run, correction_name))
        if not file_path.is_file():
            raise ValueError(f"{folder} holds no comparison of the benchmark {run_name} against the correction "
                             f"{correction_name}: {file_path} does not exist")
        frame = pd.read_csv(file_path)
        # typed as evaluation.store types its own results tables
        against[correction_name] = frame.astype({column: kind for column, kind in evaluation_store.READ_TYPES.items()
                                                 if column in frame})
    return against


def sources(output_dir, evaluation_name: str, source_run: str, window, raw_name: str, corrections: dict,
            benchmarks: dict = None) -> dict:
    """The raw density, each correction and each benchmark for window, keyed by RAW and their names, raw first."""
    benchmarks = {} if benchmarks is None else benchmarks
    if len(corrections) > len(CORRECTION_STYLES):
        raise ValueError(f"at most {len(CORRECTION_STYLES)} corrections have a style, got {list(corrections)}")
    if len(benchmarks) > len(BENCHMARK_STYLES):
        raise ValueError(f"at most {len(BENCHMARK_STYLES)} benchmark(s) have a style, got {list(benchmarks)}")
    shared = [run_name for run_name in benchmarks if run_name in corrections or run_name == RAW]
    if shared:
        raise ValueError(f"benchmarks {shared} share a key with the raw density or a correction")
    loaded = {RAW: raw_source(output_dir, evaluation_name, source_run, window, raw_name)}
    for (correction_name, name), style in zip(corrections.items(), CORRECTION_STYLES):
        results = store.load_block(output_dir, evaluation_name, source_run, correction_name, window)
        loaded[correction_name] = _source(name, style, CORRECTION, results, results["baseline"], results["comparison"])
    for (run_name, name), style in zip(benchmarks.items(), BENCHMARK_STYLES):
        # a benchmark block holds the files of a correction block, so it loads the same way
        results = store.load_block(output_dir, evaluation_name, source_run, run_name, window)
        against = _against_corrections(output_dir, evaluation_name, source_run, run_name, window, corrections)
        loaded[run_name] = _source(name, style, BENCHMARK, results, results["baseline"], results["comparison"],
                                   against)
    _check_same_settings(list(loaded.values()))
    return loaded


def sources_part(sources: dict, keys) -> dict:
    """The raw density and the sources of keys in that order, each with the style it has in sources."""
    keys = list(keys)
    unknown = [key for key in keys if key == RAW or key not in sources]
    if unknown:
        raise ValueError(f"{unknown} are not corrections or benchmarks among the sources {list(sources)}")
    return {RAW: sources[RAW], **{key: sources[key] for key in keys}}


def confidence_level(sources: dict) -> float:
    """The confidence level every band of the sources was computed at, read from the stored spec."""
    return sources[RAW]["spec"]["confidence_level"]


def _others(sources: dict) -> list:
    """Every source but the raw density, in order: the corrections, then any benchmark."""
    return [source for key, source in sources.items() if key != RAW]


def _words(others: list) -> dict:
    """The words of a text about these sources besides the raw density, by their kinds."""
    kinds = {source["kind"] for source in others}
    if BENCHMARK not in kinds:
        return CORRECTION_WORDS
    if kinds == {BENCHMARK} and len(others) == 1:
        return BENCHMARK_WORDS
    return BOTH_WORDS


def heading(raw_full: dict, sources: dict, sample: str) -> str:
    """One line naming the sample, both windows, the confidence level and the position clip, all from the specs."""
    _check_same_settings([raw_full, *sources.values()])
    spec = raw_full["spec"]
    return (f"Sample {sample}. Raw accuracy: trade dates {_window_text(spec)}. {_words(_others(sources))['heading']}: "
            f"trade dates {_window_text(sources[RAW]['spec'])}. Every band: {_level_text(spec)} level. Position clip "
            f"c: {spec['position_clip']:g}. All read from the stored block specs.")


def _quietly(load, *args, **kwargs):
    """load(*args, **kwargs) with the line the storage loaders print kept out of the output."""
    # curves, fits and params are stored on some sessions only, so that line lists sessions with no file by design
    with contextlib.redirect_stdout(io.StringIO()):
        return load(*args, **kwargs)


def load_curves(output_dir, evaluation_name: str, source_run: str, correction_name: str, window):
    """The stored curves of a curve correction with fit dates in window, (start, end)."""
    roots = store.raw_roots(output_dir, evaluation_name, source_run)
    return _quietly(store.load_curves, output_dir, evaluation_name, source_run, correction_name, roots, *window)


def load_fits(output_dir, evaluation_name: str, source_run: str, correction_name: str, window):
    """The stored fits of a state or tilt correction with fit dates in window, (start, end)."""
    roots = store.raw_roots(output_dir, evaluation_name, source_run)
    return _quietly(store.load_fits, output_dir, evaluation_name, source_run, correction_name, roots, *window)


def regression_tables(output_dir, evaluation_name: str, source_run: str, correction_name: str, fit_date,
                      confidence_level: float) -> list:
    """regression.regression_tables, with the load line of the stored fit kept out and no note under a coefficient block."""
    tables = _quietly(regression.regression_tables, output_dir, evaluation_name, source_run, correction_name, fit_date,
                      confidence_level)
    # header and coefficient block alternate; the notebook explains the coefficient columns once, above the tables
    for coefficients in tables[1::2]:
        coefficients.set_caption("")
    return tables


def _by_distance(chosen, label: str) -> pd.DataFrame:
    """Lines indexed by distance in order; raise on a repeated distance."""
    indexed = chosen.set_index("distance").sort_index()
    if indexed.index.has_duplicates:
        raise ValueError(f"{label}: lines repeat a distance")
    return indexed


def _lines(lines, sample: str, measure: str, label: str, split: str = measures.ALL) -> pd.DataFrame:
    """Stored lines of one sample, split and measure indexed by distance; raise when there are none."""
    chosen = lines[(lines["sample"] == sample) & (lines["split"] == split) & (lines["measure"] == measure)]
    if chosen.empty:
        raise ValueError(f"{label}: no lines for sample {sample!r}, split {split!r} and measure {measure!r}")
    return _by_distance(chosen, label)


def _gain_lines(source: dict, sample: str) -> pd.DataFrame:
    """The stored log score gain of a correction or benchmark over the raw density on its rows, indexed by distance."""
    if source["gain"] is None:
        raise ValueError(f"{source['name']} holds no log score gain; only a correction or a benchmark does")
    chosen = source["gain"][source["gain"]["sample"] == sample]
    if chosen.empty:
        raise ValueError(f"{source['name']}: no gain lines for sample {sample!r}")
    return _by_distance(chosen, f"{source['name']} gain")


def _at(indexed, distances, label: str) -> pd.DataFrame:
    """The lines at distances, in that order; raise naming every distance with no line."""
    missing = [distance for distance in distances if distance not in indexed.index]
    if missing:
        raise ValueError(f"{label}: no line at distances {missing}")
    return indexed.loc[list(distances)]


def _count_parts(lines, sample: str, distances, label: str, split: str = measures.ALL) -> pd.DataFrame:
    """Rows scored at each distance, from the centre lines."""
    chosen = _at(_lines(lines, sample, CENTRE, label, split), distances, label)
    return pd.DataFrame({COUNT: chosen["rows"].to_numpy(dtype=float)}, index=pd.Index(distances, name=DISTANCE_INDEX))


def _band_parts(chosen, right_values, with_band: bool) -> pd.DataFrame:
    """Estimate, band and whether the band leaves out the right value; the band parts are left out unless with_band."""
    low, high = chosen["band_low"].to_numpy(dtype=float), chosen["band_high"].to_numpy(dtype=float)
    right = np.asarray(right_values, dtype=float)
    has_band = ~np.isnan(low) & ~np.isnan(high)
    parts = {ESTIMATE: chosen["estimate"].to_numpy(dtype=float)}
    if with_band:
        parts.update({LOW: low, HIGH: high})
    parts[MISSES] = has_band & ~((low <= right) & (right <= high))
    return pd.DataFrame(parts, index=pd.Index(chosen.index, name=DISTANCE_INDEX))


def _measure_parts(lines, sample: str, measure: str, distances, label: str, split: str = measures.ALL,
                   with_band: bool = True) -> pd.DataFrame:
    """The parts of one measure at each distance."""
    chosen = _at(_lines(lines, sample, measure, label, split), distances, label)
    return _band_parts(chosen, chosen["right_value"], with_band)


def _gain_parts(source: dict, sample: str, distances, with_band: bool = True) -> pd.DataFrame:
    """The parts of the log score gain at each distance; its band is judged against 0."""
    chosen = _at(_gain_lines(source, sample), distances, f"{source['name']} gain")
    return _band_parts(chosen, np.zeros(len(chosen)), with_band)


def _number(value) -> str:
    """A number with DECIMALS decimals."""
    return f"{value:.{DECIMALS}f}"


def _cell(parts) -> tuple:
    """(text, shaded) of one cell: a count, or 'estimate (low to high)', shaded when the band misses."""
    count = parts.get(COUNT, np.nan)
    if pd.notna(count):
        return str(int(count)), False
    estimate = parts.get(ESTIMATE, np.nan)
    if pd.isna(estimate):
        return "", False
    text = _number(estimate)
    low, high = parts.get(LOW, np.nan), parts.get(HIGH, np.nan)
    if pd.notna(low) and pd.notna(high):
        text += f" ({_number(low)} to {_number(high)})"
    misses = parts.get(MISSES, False)
    return text, bool(pd.notna(misses) and misses)


def _styled(values, caption: str):
    """The table of a values frame: one column per group of parts, shaded and marked where the band misses."""
    groups = values.columns.droplevel(-1).unique()
    texts, marks = {}, {}
    for group in groups:
        # the columns of one group by their full keys, so the columns need not be sorted
        key = group if isinstance(group, tuple) else (group,)
        columns = [column for column in values.columns if column[:-1] == key]
        group_parts = values[columns].set_axis([column[-1] for column in columns], axis=1)
        cells = [_cell(parts) for _, parts in group_parts.iterrows()]
        texts[group] = [text + MISS_MARK if marked else text for text, marked in cells]
        marks[group] = [marked for _, marked in cells]
    shown = pd.DataFrame(texts, index=values.index)
    shades = pd.DataFrame(np.where(pd.DataFrame(marks, index=values.index), MISS_SHADE, ""), index=shown.index,
                          columns=shown.columns)
    return shown.style.apply(lambda _: shades, axis=None).set_caption(caption).set_table_styles(CAPTION_STYLE)


def _ordered(values, groups: list) -> pd.DataFrame:
    """values with its columns grouped as in groups, the parts of each group in PARTS order."""
    columns = [(*([group] if not isinstance(group, tuple) else group), part) for group in groups for part in PARTS]
    return values[[column for column in columns if column in values.columns]]


def _caption(text: str, flag: str = "") -> str:
    """A one-line caption, with a flag on a second line when there is one."""
    return f"{text}<br>{flag}" if flag else text


def _ranges_text(distances: list) -> str:
    """Distances as text with runs written as ranges, e.g. '1 to 24, 29, 34'."""
    runs, start = [], distances[0]
    for previous, current in zip(distances, [*distances[1:], None]):
        # a run ends at the last distance, or where the next one does not follow on
        if current is None or current != previous + 1:
            runs.append(str(start) if start == previous else f"{start} to {previous}")
            start = current
    return ", ".join(runs)


def _fewer_rows_note(sources: dict, sample: str, distances) -> str:
    """A flag naming every distance where another source has fewer rows than the raw density, or ''; raise on more."""
    raw = _count_parts(sources[RAW]["lines"], sample, distances, sources[RAW]["name"])[COUNT]
    notes = []
    for source in _others(sources):
        rows = _count_parts(source["lines"], sample, distances, source["name"])[COUNT]
        more = [distance for distance in distances if rows[distance] > raw[distance]]
        if more:
            raise ValueError(f"{source['name']} has more rows than the raw density at distances {more}")
        fewer = [distance for distance in distances if rows[distance] < raw[distance]]
        if fewer:
            notes.append(f"{source['name']} at distances {_ranges_text(fewer)}")
    if not notes:
        return ""
    return "Fewer rows than the raw density: " + "; ".join(notes)


def rows_by_window_values(window_sources: list, sample: str, distances: list) -> pd.DataFrame:
    """Rows at each distance, one column per window of trade dates."""
    return pd.concat({_window_text(source["spec"]): _count_parts(source["lines"], sample, distances, source["name"])
                      for source in window_sources}, axis=1)


def rows_by_window(window_sources: list, sample: str, distances: list):
    """Rows of the sample at each core distance in each window."""
    caption = f"Rows at the core distances by window, {sample} sample"
    return _styled(rows_by_window_values(window_sources, sample, distances), caption)


def estimates_values(source: dict, sample: str, distances: list, measure_names) -> pd.DataFrame:
    """Rows, then each measure's estimate and band at each distance, for one source."""
    parts = {ROWS_LABEL: _count_parts(source["lines"], sample, distances, source["name"])}
    for measure in measure_names:
        parts[LABELS[measure]] = _measure_parts(source["lines"], sample, measure, distances, source["name"])
    return pd.concat(parts, axis=1)


def estimates(source: dict, sample: str, distances: list, measure_names):
    """One source, one line per distance, every measure with its band."""
    spec = source["spec"]
    caption = f"{source['name']}, {sample} sample, {_window_text(spec)}"
    return _styled(estimates_values(source, sample, distances, measure_names), caption)


def splits_values(source: dict, sample: str) -> pd.DataFrame:
    """Rows, centre and width at each distance with a closed-days split, one line per split."""
    lines = source["lines"]
    split_lines = lines[(lines["sample"] == sample) & lines["split"].isin(list(SPLIT_LABELS))]
    if split_lines.empty:
        raise ValueError(f"{source['name']}: no closed-days split lines in the {sample} sample")
    distances = sorted(set(split_lines["distance"].tolist()))
    frames = {}
    for split, split_label in SPLIT_LABELS.items():
        parts = {ROWS_LABEL: _count_parts(lines, sample, distances, source["name"], split)}
        for measure in SPLIT_MEASURES:
            parts[LABELS[measure]] = _measure_parts(lines, sample, measure, distances, source["name"], split)
        frames[split_label] = pd.concat(parts, axis=1)
    values = pd.concat(frames, names=[SPLIT_INDEX, DISTANCE_INDEX]).swaplevel()
    order = pd.MultiIndex.from_tuples([(distance, label) for distance in distances for label in SPLIT_LABELS.values()],
                                      names=[DISTANCE_INDEX, SPLIT_INDEX])
    return values.reindex(order)


def splits(source: dict, sample: str):
    """The short distances split by whether the window holds a closed day."""
    spec = source["spec"]
    caption = f"{source['name']} by closed days, {sample} sample, {_window_text(spec)}"
    return _styled(splits_values(source, sample), caption)


def short_distances_values(sources: dict, sample: str, distances: list) -> pd.DataFrame:
    """Rows, centre, width and below-forward gap of every source, then each other source's gain, at each distance."""
    parts = {(ROWS_LABEL, source["name"]): _count_parts(source["lines"], sample, distances, source["name"])
             for source in sources.values()}
    for measure in PAIR_MEASURES:
        for source in sources.values():
            parts[(LABELS[measure], source["name"])] = _measure_parts(source["lines"], sample, measure, distances,
                                                                      source["name"], with_band=False)
    for source in _others(sources):
        parts[(LABELS[GAIN], source["name"])] = _gain_parts(source, sample, distances)
    return pd.concat(parts, axis=1)


def short_distances(sources: dict, sample: str, distances: list):
    """Every short distance, all sources side by side, and each other source's gain with its band."""
    spec = sources[RAW]["spec"]
    caption = _caption(f"All densities, {sample} sample, {_window_text(spec)}",
                       _fewer_rows_note(sources, sample, distances))
    return _styled(short_distances_values(sources, sample, distances), caption)


def raw_against_corrected_values(sources: dict, correction: str, sample: str, distances: list) -> pd.DataFrame:
    """Two lines per distance, the raw density on the correction's rows and the correction, every measure and gain."""
    source = sources[correction]
    # each side: its lines, and whether it carries the gain, which only the corrected side has
    sides = {sources[RAW]["name"]: (source["baseline"], False), source["name"]: (source["lines"], True)}
    frames = {}
    for side, (lines, with_gain) in sides.items():
        parts = {ROWS_LABEL: _count_parts(lines, sample, distances, side)}
        for measure in ACCURACY_MEASURES:
            parts[LABELS[measure]] = _measure_parts(lines, sample, measure, distances, side)
        if with_gain:
            parts[LABELS[GAIN]] = _gain_parts(source, sample, distances)
        frames[side] = pd.concat(parts, axis=1)
    values = pd.concat(frames, names=[SOURCE_INDEX, DISTANCE_INDEX]).swaplevel()
    order = pd.MultiIndex.from_tuples([(distance, side) for distance in distances for side in sides],
                                      names=[DISTANCE_INDEX, SOURCE_INDEX])
    return values.reindex(order)


def raw_against_corrected(sources: dict, correction: str, sample: str, distances: list):
    """One correction or benchmark against the raw density on the same rows, two lines per distance."""
    source = sources[correction]
    spec = source["spec"]
    caption = f"{source['name']} against raw, same rows, {sample} sample, {_window_text(spec)}"
    return _styled(raw_against_corrected_values(sources, correction, sample, distances), caption)


def side_by_side_values(sources: dict, sample: str, distances: list) -> pd.DataFrame:
    """A rows block, then one block per measure; one column per source."""
    blocks = {ROWS_LABEL: pd.concat({source["name"]: _count_parts(source["lines"], sample, distances, source["name"])
                                     for source in sources.values()}, axis=1)}
    for measure in ACCURACY_MEASURES:
        blocks[LABELS[measure]] = pd.concat(
            {source["name"]: _measure_parts(source["lines"], sample, measure, distances, source["name"])
             for source in sources.values()}, axis=1)
    values = pd.concat(blocks, names=[BLOCK_INDEX, DISTANCE_INDEX])
    return _ordered(values, [source["name"] for source in sources.values()])


def side_by_side(sources: dict, sample: str, distances: list):
    """Every source side by side, a rows block first, then one block per measure."""
    spec = sources[RAW]["spec"]
    caption = _caption(f"All densities, {sample} sample, {_window_text(spec)}",
                       _fewer_rows_note(sources, sample, distances))
    return _styled(side_by_side_values(sources, sample, distances), caption)


def gains_values(sources: dict, sample: str, distances: list) -> pd.DataFrame:
    """The log score gain of each other source at each distance."""
    return pd.concat({source["name"]: _gain_parts(source, sample, distances) for source in _others(sources)},
                     axis=1)


def gains(sources: dict, sample: str, distances: list):
    """The gain of each other source over the raw density, with its band."""
    spec = sources[RAW]["spec"]
    caption = f"Log score gain over raw, {sample} sample, {_window_text(spec)}"
    return _styled(gains_values(sources, sample, distances), caption)


def _score_line(source: dict, sample: str, distances: list) -> dict:
    """The scoreboard numbers of one correction over distances."""
    line = {}
    for measure in SCORE_MEASURES:
        before = _at(_lines(source["baseline"], sample, measure, source["name"]), distances, source["name"])
        after = _at(_lines(source["lines"], sample, measure, source["name"]), distances, source["name"])
        if not np.array_equal(before["rows"].to_numpy(), after["rows"].to_numpy()):
            raise ValueError(f"{source['name']} {measure}: the baseline and the corrected lines hold different rows")
        if before["estimate"].isna().any() or after["estimate"].isna().any():
            raise ValueError(f"{source['name']} {measure}: an estimate is missing between distances "
                             f"{distances[0]} and {distances[-1]}")
        weights = after["rows"].to_numpy(dtype=float)
        miss_before = (before["estimate"] - before["right_value"]).abs().to_numpy()
        miss_after = (after["estimate"] - after["right_value"]).abs().to_numpy()
        line[(LABELS[measure], "Mean miss before", ESTIMATE)] = np.average(miss_before, weights=weights)
        line[(LABELS[measure], "Mean miss after", ESTIMATE)] = np.average(miss_after, weights=weights)
        line[(LABELS[measure], "Distances closer", COUNT)] = int((miss_after < miss_before).sum())
    gain = _at(_gain_lines(source, sample), distances, f"{source['name']} gain")
    line[(LABELS[GAIN], "Mean", ESTIMATE)] = np.average(gain["estimate"], weights=gain["rows"].to_numpy(dtype=float))
    line[(LABELS[GAIN], "Distances above 0", COUNT)] = int((gain["estimate"] > 0).sum())
    line[(LABELS[GAIN], "Band above 0", COUNT)] = int((gain["band_low"] > 0).sum())
    line[(LABELS[GAIN], "Band below 0", COUNT)] = int((gain["band_high"] < 0).sum())
    line[(DISTANCES_LABEL, "Scored", COUNT)] = len(distances)
    return line


def scoreboard_values(sources: dict, sample: str, last_distance: int) -> pd.DataFrame:
    """One line per other source: weighted mean misses before and after, distances closer, and the gain counts."""
    distances = list(range(1, last_distance + 1))
    others = _others(sources)
    lines = {source["name"]: _score_line(source, sample, distances) for source in others}
    values = pd.DataFrame(list(lines.values()), index=pd.Index(list(lines), name=_words(others)["index"]))
    values.columns = pd.MultiIndex.from_tuples(values.columns)
    return values


def scoreboard(sources: dict, sample: str, last_distance: int):
    """How often and by how much each other source moves the measures toward the right values."""
    spec = sources[RAW]["spec"]
    caption = f"Scoreboard, distances 1 to {last_distance}, {sample} sample, {_window_text(spec)}"
    return _styled(scoreboard_values(sources, sample, last_distance), caption)


def _benchmark(sources: dict, benchmark: str) -> dict:
    """The source of key benchmark; raise unless it is a benchmark."""
    if benchmark not in sources or sources[benchmark]["kind"] != BENCHMARK:
        raise ValueError(f"{benchmark!r} is not a benchmark among the sources {list(sources)}")
    return sources[benchmark]


def _over_benchmark(sources: dict, benchmark: str, sample: str) -> dict:
    """(lines, style) of each other density's gain over the benchmark, indexed by distance, keyed by its name."""
    source = _benchmark(sources, benchmark)
    stored = {sources[RAW]["name"]: (source["gain"], sources[RAW]["style"])}
    for key, other in sources.items():
        if other["kind"] != CORRECTION:
            continue
        if key not in source["against"]:
            raise ValueError(f"{source['name']} holds no comparison against the correction {key}")
        stored[other["name"]] = (source["against"][key], other["style"])
    turned = {}
    for name, (comparison, style) in stored.items():
        label = f"{name} over the {source['name']}"
        chosen = comparison[comparison["sample"] == sample]
        if chosen.empty:
            raise ValueError(f"{label}: no comparison lines for sample {sample!r}")
        indexed = _by_distance(chosen, label)
        # stored: benchmark minus the other density; shown: the other minus the benchmark, so the band turns over
        turned[name] = (indexed.assign(estimate=-indexed["estimate"], band_low=-indexed["band_high"],
                                       band_high=-indexed["band_low"]), style)
    return turned


def head_to_head_values(sources: dict, benchmark: str, sample: str, distances: list) -> pd.DataFrame:
    """Rows used, then the log score gain over the benchmark at each distance, one block per other density."""
    parts = {}
    for name, (indexed, _) in _over_benchmark(sources, benchmark, sample).items():
        chosen = _at(indexed, distances, f"{name} over the benchmark")
        parts[(name, ROWS_LABEL)] = pd.DataFrame({COUNT: chosen["rows"].to_numpy(dtype=float)},
                                                 index=pd.Index(distances, name=DISTANCE_INDEX))
        parts[(name, LABELS[GAIN])] = _band_parts(chosen, np.zeros(len(chosen)), True)
    return pd.concat(parts, axis=1)


def head_to_head(sources: dict, benchmark: str, sample: str, distances: list):
    """The raw density's and each correction's log score gain over the benchmark, with its band."""
    source = _benchmark(sources, benchmark)
    spec = source["spec"]
    caption = f"Log score gain over the {source['name']}, {sample} sample, {_window_text(spec)}"
    return _styled(head_to_head_values(sources, benchmark, sample, distances), caption)


def _frame(size: tuple, title: str, rows: int, columns: int) -> tuple:
    """A figure with a title, a subfigure for the note and its panels; returns (figure, subfigure, flat axes)."""
    figure = Figure(figsize=size, layout="constrained")
    figure.suptitle(title, fontsize=TITLE_SIZE, color=TEXT_COLOR)
    panel = figure.subfigures()
    return figure, panel, panel.subplots(rows, columns, squeeze=False).ravel()


def _style(axes, x_label: str, y_label: str) -> None:
    """Axis labels, a light grid behind the data and no top or right frame."""
    axes.set_xlabel(x_label, color=TEXT_COLOR)
    axes.set_ylabel(y_label, color=TEXT_COLOR)
    axes.grid(color=GRID_COLOR, linewidth=GRID_WIDTH)
    axes.set_axisbelow(True)
    axes.spines[["top", "right"]].set_visible(False)


def _legend(figure, axes_list) -> None:
    """One legend below the panels with each label once, so it never covers the data."""
    handles, labels = [], []
    for axes in axes_list:
        for handle, label in zip(*axes.get_legend_handles_labels()):
            if label not in labels:
                handles.append(handle)
                labels.append(label)
    figure.legend(handles, labels, loc="outside lower center", ncols=min(LEGEND_COLUMNS, len(labels)), frameon=False)


def _distance_axis(axes, core_distances: list, last_distance: int) -> None:
    """Log x axis with the core distances up to last_distance as its only ticks."""
    axes.set_xscale("log")
    ticks = [distance for distance in core_distances if distance <= last_distance]
    axes.set_xticks(ticks, labels=[str(distance) for distance in ticks])
    axes.minorticks_off()


def _curve(indexed, last_distance: int, core_distances: list, label: str) -> pd.DataFrame:
    """Lines up to last_distance; raise when a core distance up to it has no line."""
    _at(indexed, [distance for distance in core_distances if distance <= last_distance], label)
    return indexed[indexed.index <= last_distance]


def _panel(axes, entries: list, kind: str, right_value: float, right_label: str, last_distance: int,
           core_distances: list, level: str) -> list:
    """Draw (name, lines, style, shaded) entries of one measure; returns where a shaded band leaves the y limits."""
    low, high = Y_LIMITS[kind]
    cut = []
    for name, chosen, style, shaded in entries:
        estimate = chosen["estimate"]
        outside = chosen.index[(estimate < low) | (estimate > high)].tolist()
        if outside:
            raise ValueError(f"the {name} line of {LABELS[kind]} leaves the y limits {Y_LIMITS[kind]} at distances "
                             f"{outside}; widen Y_LIMITS in review/compare.py")
        if shaded:
            axes.fill_between(chosen.index, chosen["band_low"], chosen["band_high"], color=style["color"],
                              alpha=BAND_ALPHA, linewidth=0, label=f"{name}: {level} band")
            off = chosen.index[(chosen["band_low"] < low) | (chosen["band_high"] > high)].tolist()
            if off:
                cut.append(f"{name} in {LABELS[kind]} {_where_text(off)}")
        axes.plot(chosen.index, estimate, color=style["color"], linestyle=style["linestyle"], linewidth=LINE_WIDTH,
                  label=name)
    axes.axhline(right_value, color=GUIDE_COLOR, linewidth=GUIDE_WIDTH, linestyle="dashed", label=right_label)
    _distance_axis(axes, core_distances, last_distance)
    axes.set_ylim(low, high)
    axes.set_title(LABELS[kind], color=TEXT_COLOR)
    _style(axes, X_LABEL, f"{LABELS[kind]} ({UNITS[kind]})")
    return cut


def _where_text(distances: list) -> str:
    """Where a band runs off its panel: one distance, one run of distances, or the first and last of several runs."""
    if len(distances) == 1:
        return f"at distance {distances[0]}"
    runs = _ranges_text(distances)
    if "," not in runs:
        return f"at distances {runs}"
    return f"at {len(distances)} distances from {distances[0]} to {distances[-1]}"


def _set_note(figure, panel, cut: list) -> None:
    """A note under a figure's title, wrapped to its width, only when a shaded band runs off its panel."""
    if not cut:
        return
    width = int(figure.get_size_inches()[0] * NOTE_CHARACTERS_PER_INCH)
    text = "A band runs off the panel: " + "; ".join(cut) + "."
    panel.suptitle(textwrap.fill(text, width), fontsize=NOTE_SIZE, color=TEXT_COLOR)


def _measure_entry(source: dict, lines, name: str, measure: str, sample: str, last_distance: int,
                   core_distances: list, shaded: bool) -> tuple:
    """(name, lines up to last_distance, style, shaded) of one source's measure."""
    chosen = _curve(_lines(lines, sample, measure, name), last_distance, core_distances, name)
    return name, chosen, source["style"], shaded


def _right_value(lines, sample: str, measure: str, label: str) -> float:
    """The stored right value of a measure."""
    return float(_lines(lines, sample, measure, label)["right_value"].iloc[0])


def measure_curve(source: dict, measure: str, sample: str, last_distance: int, core_distances: list) -> Figure:
    """One measure of one source at every distance up to last_distance, with its band."""
    spec = source["spec"]
    title = f"{LABELS[measure]} by distance: {source['name']}, {_window_text(spec)}"
    figure, panel, (axes,) = _frame(ONE_PANEL_SIZE_INCHES, title, 1, 1)
    entry = _measure_entry(source, source["lines"], source["name"], measure, sample, last_distance, core_distances,
                           True)
    right = _right_value(source["lines"], sample, measure, source["name"])
    cut = _panel(axes, [entry], measure, right, RIGHT_LABEL, last_distance, core_distances, _level_text(spec))
    _set_note(figure, panel, cut)
    _legend(figure, [axes])
    return figure


def bucket_values(rows: list, sample: str, distances: list) -> pd.DataFrame:
    """The stored share of each bucket of u and the rows behind it, per source and distance, all rows."""
    panels = []
    for source in rows:
        shares = source["buckets"]
        chosen = shares[(shares["sample"] == sample) & (shares["row_set"] == measures.ALL_ROWS)]
        for distance in distances:
            panel = chosen[chosen["distance"] == distance].sort_values("bucket")
            if panel.empty:
                raise ValueError(f"{source['name']}: no bucket shares for sample {sample!r} at distance {distance}")
            if panel["rows"].nunique() != 1:
                raise ValueError(f"{source['name']}: the buckets at distance {distance} hold different row counts")
            panels.append(panel.assign(source=source["name"])[["source", "distance", "bucket", "share", "rows"]])
    values = pd.concat(panels, ignore_index=True)
    too_tall = values[values["share"] > BUCKET_Y_LIMIT]
    if not too_tall.empty:
        raise ValueError(f"bucket shares above the y limit {BUCKET_Y_LIMIT}; raise BUCKET_Y_LIMIT in "
                         f"review/compare.py:\n{too_tall.to_string(index=False)}")
    return values


def _bucket_rows_note(values, rows: list) -> str:
    """A flag naming each source with fewer rows than the raw density at a distance, or ''; raise where more."""
    raw = [source for source in rows if source["kind"] == RAW]
    if not raw:
        return ""
    others = [source for source in rows if source["kind"] != RAW]
    counts = values.groupby(["source", "distance"])["rows"].first()
    fewer = []
    for source in others:
        for distance in values["distance"].unique():
            difference = counts[(source["name"], distance)] - counts[(raw[0]["name"], distance)]
            if difference > 0:
                raise ValueError(f"{source['name']} has more rows than the raw density at distance {distance}")
            if difference < 0 and source["name"] not in fewer:
                fewer.append(source["name"])
    return f"Fewer rows than the raw density: {', '.join(fewer)}; see n in each panel." if fewer else ""


def _bucket_panel(axes, panel, source: dict) -> None:
    """Ten bars of one source at one distance, a dashed line at an equal share, and the row count inside."""
    count = len(panel)
    # bucket b holds u from (b - 1) / count to b / count; its bar stands at the middle
    axes.bar((panel["bucket"] - 0.5) / count, panel["share"], width=BAR_WIDTH / count, color=source["style"]["color"],
             alpha=BAR_ALPHA)
    axes.axhline(1 / count, color=TEXT_COLOR, linewidth=GUIDE_WIDTH, linestyle="dashed", zorder=3)
    axes.text(*COUNT_POSITION, f"n = {int(panel['rows'].iloc[0])}", transform=axes.transAxes, ha="left", va="top",
              fontsize=COUNT_SIZE, color=TEXT_COLOR)
    axes.grid(axis="y", color=GRID_COLOR, linewidth=GRID_WIDTH)
    axes.set_axisbelow(True)
    axes.spines[["top", "right"]].set_visible(False)


def _bucket_legend(footer, rows: list, buckets: int) -> None:
    """One legend entry per source in its bar colour, then the dashed equal share."""
    handles = [Patch(facecolor=source["style"]["color"], alpha=BAR_ALPHA, label=source["name"]) for source in rows]
    handles.append(Line2D([], [], color=TEXT_COLOR, linewidth=GUIDE_WIDTH, linestyle="dashed",
                          label=f"{RIGHT_LABEL}: an equal share, 1 in {buckets}"))
    footer.legend(handles=handles, loc="upper center", ncols=len(handles), frameon=False)


def _bucket_figure(rows: list, sample: str, distances: list, title: str) -> Figure:
    """One row of panels per source and one column per distance, on one fixed y axis, with one legend below."""
    values = bucket_values(rows, sample, distances)
    note = textwrap.fill(_bucket_rows_note(values, rows), int(BUCKET_WIDTH_INCHES * NOTE_CHARACTERS_PER_INCH))
    grid_inches = BUCKET_ROW_INCHES * len(rows) + BUCKET_FRAME_INCHES
    # the footer holds the legend, and a flag below it only when there is one
    footer_inches = BUCKET_LEGEND_INCHES + NOTE_LINE_INCHES * (note.count("\n") + 1 if note else 0)
    figure = Figure(figsize=(BUCKET_WIDTH_INCHES, grid_inches + footer_inches), layout="constrained")
    figure.suptitle(title, fontsize=TITLE_SIZE, color=TEXT_COLOR)
    # the panels above, the legend and the note in a footer of their own below, so neither covers an axis label
    top, footer = figure.subfigures(2, 1, height_ratios=[grid_inches, footer_inches])
    # shared axes, so tick labels show on the left column and the bottom row only
    grid = top.subplots(len(rows), len(distances), sharex=True, sharey=True, squeeze=False)
    for row_number, source in enumerate(rows):
        for column_number, distance in enumerate(distances):
            axes = grid[row_number, column_number]
            chosen = values[(values["source"] == source["name"]) & (values["distance"] == distance)]
            _bucket_panel(axes, chosen, source)
            if row_number == 0:
                axes.set_title(f"distance {distance}", color=TEXT_COLOR)
            if column_number == 0:
                axes.set_ylabel(source["name"], color=TEXT_COLOR, fontweight="bold")
    grid[0, 0].set_xlim(0, 1)
    grid[0, 0].set_xticks(BUCKET_X_TICKS, labels=[f"{tick:g}" for tick in BUCKET_X_TICKS])
    # ticks first, as setting ticks can widen the limits; linspace ends exactly at the limit
    grid[0, 0].set_yticks(np.linspace(0, BUCKET_Y_LIMIT, round(BUCKET_Y_LIMIT / BUCKET_Y_STEP) + 1))
    grid[0, 0].set_ylim(0, BUCKET_Y_LIMIT)
    top.supxlabel(BUCKET_X_LABEL, color=TEXT_COLOR)
    top.supylabel(BUCKET_Y_LABEL, color=TEXT_COLOR)
    _bucket_legend(footer, rows, int(values["bucket"].max()))
    if note:
        footer.text(0.5, 0, note, ha="center", va="bottom", fontsize=NOTE_SIZE, color=TEXT_COLOR)
    return figure


def bucket_strip(source: dict, sample: str, distances: list) -> Figure:
    """Where the closes landed inside one source's density, one panel per distance."""
    title = f"Where closes landed: {source['name']}, {_window_text(source['spec'])}"
    return _bucket_figure([source], sample, distances, title)


def bucket_pair(sources: dict, correction: str, sample: str, distances: list) -> Figure:
    """Where the closes landed: the raw stored block above one other source, one panel per distance."""
    rows = [sources[RAW], sources[correction]]
    title = f"Where closes landed: raw and {rows[1]['name']}, {_window_text(rows[1]['spec'])}"
    return _bucket_figure(rows, sample, distances, title)


def bucket_grid(sources: dict, sample: str, distances: list) -> Figure:
    """Where the closes landed under every source, one row per source."""
    rows = list(sources.values())
    window = _window_text(rows[0]["spec"])
    title = (f"Where closes landed: {rows[0]['name']}, {window}" if len(rows) == 1
             else f"Where closes landed under every density, {window}")
    return _bucket_figure(rows, sample, distances, title)


def _sample_flag(sample: str) -> str:
    """The row flag of a sample; raise on an unknown sample."""
    if sample not in measures.SAMPLES:
        raise ValueError(f"sample must be one of {list(measures.SAMPLES)}, got {sample!r}")
    return measures.SAMPLES[sample]


def _gap_curve_window(sources: dict) -> tuple:
    """The block every source was scored on, (block_start, block_end); raise when the sources differ."""
    spec = sources[RAW]["spec"]
    window = (spec["block_start"], spec["block_end"])
    differ = [source["name"] for source in sources.values()
              if (source["spec"]["block_start"], source["spec"]["block_end"]) != window]
    if differ:
        raise ValueError(f"{differ} were scored on another block than {_window_text(spec)}")
    return window


def _gap_curve_load(output_dir, evaluation_name: str, source_run: str, key: str, window: tuple, sample: str,
                    distances: list) -> pd.DataFrame:
    """One source's stored rows of the sample at distances in window; raise when one of them has no u."""
    flag = _sample_flag(sample)
    roots = store.raw_roots(output_dir, evaluation_name, source_run)
    read = {"columns": [*GAP_CURVE_ROW_COLUMNS, flag, "u"], "filters": [("sessions_to_expiry", "in", distances)]}
    if key == RAW:
        rows = _quietly(evaluation_store.load_rows, output_dir, evaluation_name, store.raw_source_name(source_run),
                        roots, *window, **read)
    else:
        rows = _quietly(store.load_rows, output_dir, evaluation_name, source_run, key, roots, *window, **read)
    kept = rows[rows[flag]].reset_index(drop=True)
    missing = int(kept["u"].isna().sum())
    if missing:
        raise ValueError(f"{key}: {missing} rows of the {sample} sample at distances {distances} have no u")
    return kept


def gap_curve_rows(output_dir, evaluation_name: str, source_run: str, sources: dict, sample: str, distances: list,
                   loaded: dict = None) -> dict:
    """The stored rows of the sample at distances of every source over the sources' block; loaded rows are reused."""
    window, distances = _gap_curve_window(sources), list(distances)
    reused = {}
    if loaded is not None:
        wanted = {"window": window, "sample": sample, "distances": distances}
        differ = [name for name, value in wanted.items() if loaded[name] != value]
        if differ:
            raise ValueError(f"the loaded gap curve rows were read with another {', '.join(differ)}; they cannot be "
                             f"reused")
        reused = loaded["rows"]
    rows = {}
    for key in sources:
        if key in reused:
            rows[key] = reused[key]
        else:
            rows[key] = _gap_curve_load(output_dir, evaluation_name, source_run, key, window, sample, distances)
    return {"window": window, "sample": sample, "distances": distances, "rows": rows}


def _check_gap_rows(sources: dict, gap_rows: dict, sample: str, distances: list) -> None:
    """Raise unless gap_rows was read over the sources' block, for sample, at every distance and for every source."""
    problems = []
    if gap_rows["window"] != _gap_curve_window(sources):
        problems.append(f"they were read over {gap_rows['window']}, not over the sources' block")
    if gap_rows["sample"] != sample:
        problems.append(f"they hold the {gap_rows['sample']} sample, not {sample}")
    unread = [distance for distance in distances if distance not in gap_rows["distances"]]
    if unread:
        problems.append(f"they hold no rows at distances {unread}")
    missing = [key for key in sources if key not in gap_rows["rows"]]
    if missing:
        problems.append(f"they hold no rows of {missing}")
    if problems:
        raise ValueError("the gap curve rows do not fit: " + "; ".join(problems))


def _inside_line(source: dict, sample: str, distance: int) -> pd.Series:
    """The stored inside line of one source at one distance, split all."""
    return _at(_lines(source["lines"], sample, INSIDE, source["name"]), [distance], source["name"]).iloc[0]


def _positions(frame, distance: int) -> np.ndarray:
    """The u of the rows at one distance."""
    return frame.loc[frame["sessions_to_expiry"] == distance, "u"].to_numpy(dtype=float)


def _scored_positions(source: dict, frame, sample: str, distance: int) -> np.ndarray:
    """The u of a source's rows at one distance; raise unless they are the rows its stored lines were scored on."""
    u = _positions(frame, distance)
    stored = int(_inside_line(source, sample, distance)["rows"])
    if u.size != stored:
        raise ValueError(f"{source['name']}: {u.size} rows read at distance {distance}, but its stored lines were "
                         f"scored on {stored}")
    return u


def _same_rows(raw, other, name: str) -> pd.DataFrame:
    """The raw rows on exactly the rows of another source, in its order; raise when one of those has no raw row."""
    keys = measures.COMPARISON_KEYS
    same = other[keys].merge(raw, on=keys, how="inner", validate="one_to_one")
    if len(same) != len(other):
        raise ValueError(f"{len(other) - len(same)} rows of {name} have no raw row in the sample")
    return same


def _gap_curve_panel(axes, panel: dict, level: float) -> None:
    """One distance: both ranges drawn around 0, the dashed 0, then each curve, on y limits of its own."""
    x = np.linspace(0, 1, GAP_CURVE_POINTS)
    point = gap_curve.point_half_widths(x, panel["effective_rows"], level)
    whole = gap_curve.curve_half_width(panel["effective_rows"], level)
    axes.fill_between(x, -point, point, color=GUIDE_COLOR, alpha=BAND_ALPHA, linewidth=0)
    for edge in (-whole, whole):
        axes.axhline(edge, color=GUIDE_COLOR, linewidth=GUIDE_WIDTH, linestyle="dotted")
    axes.axhline(0, color=GUIDE_COLOR, linewidth=GUIDE_WIDTH, linestyle="dashed")
    tallest = whole
    for _, u, style in panel["curves"]:
        axes.plot(x, gap_curve.gaps(u, x), color=style["color"], linestyle=style["linestyle"], linewidth=LINE_WIDTH)
        tallest = max(tallest, gap_curve.largest_gap(u))
    # the range at each x never reaches past the whole-curve range, so these limits clip nothing
    axes.yaxis.set_major_locator(MaxNLocator(nbins=GAP_CURVE_Y_BINS, steps=GAP_CURVE_Y_STEPS, symmetric=True))
    axes.set_ylim(-GAP_CURVE_Y_MARGIN * tallest, GAP_CURVE_Y_MARGIN * tallest)
    axes.set_title(f"distance {panel['distance']}", color=TEXT_COLOR)
    axes.text(*COUNT_POSITION, f"n = {panel['rows']}", transform=axes.transAxes, ha="left", va="top",
              fontsize=COUNT_SIZE, color=TEXT_COLOR)
    axes.grid(color=GRID_COLOR, linewidth=GRID_WIDTH)
    axes.set_axisbelow(True)
    axes.spines[["top", "right"]].set_visible(False)


def _gap_curve_handles(curves: list, level_text: str) -> list:
    """One legend entry per curve in its style, then the dashed 0 and the two ranges."""
    handles = [Line2D([], [], color=style["color"], linestyle=style["linestyle"], linewidth=LINE_WIDTH, label=label)
               for label, _, style in curves]
    handles.append(Line2D([], [], color=GUIDE_COLOR, linewidth=GUIDE_WIDTH, linestyle="dashed", label=RIGHT_LABEL))
    handles.append(Patch(facecolor=GUIDE_COLOR, alpha=BAND_ALPHA, label=GAP_CURVE_POINT_LABEL.format(level=level_text)))
    handles.append(Line2D([], [], color=GUIDE_COLOR, linewidth=GUIDE_WIDTH, linestyle="dotted",
                          label=GAP_CURVE_WHOLE_LABEL.format(level=level_text)))
    return handles


def _gap_curve_figure(panels: list, title: str, note: str, level: float, level_text: str) -> Figure:
    """GAP_CURVE_COLUMNS panels per row; the legend in the first free slot, else in a footer, and any note below."""
    rows = math.ceil(len(panels) / GAP_CURVE_COLUMNS)
    free = rows * GAP_CURVE_COLUMNS - len(panels)
    handles = _gap_curve_handles(panels[0]["curves"], level_text)
    note = textwrap.fill(note, int(GAP_CURVE_WIDTH_INCHES * NOTE_CHARACTERS_PER_INCH))
    grid_inches = GAP_CURVE_ROW_INCHES * rows + BUCKET_FRAME_INCHES
    legend_rows = 0 if free else math.ceil(len(handles) / LEGEND_COLUMNS)
    footer_inches = BUCKET_LEGEND_INCHES * legend_rows + NOTE_LINE_INCHES * (note.count("\n") + 1 if note else 0)
    figure = Figure(figsize=(GAP_CURVE_WIDTH_INCHES, grid_inches + footer_inches), layout="constrained")
    figure.suptitle(title, fontsize=TITLE_SIZE, color=TEXT_COLOR)
    # a footer of its own below the panels, only when the legend or a note goes there
    if footer_inches:
        top, footer = figure.subfigures(2, 1, height_ratios=[grid_inches, footer_inches])
    else:
        top, footer = figure.subfigures(), None
    grid = top.subplots(rows, GAP_CURVE_COLUMNS, sharex=True, squeeze=False).ravel()
    for number, (axes, panel) in enumerate(zip(grid, panels)):
        _gap_curve_panel(axes, panel, level)
        # shared x hides the tick labels above another row; a panel with no panel below it shows its own
        if number + GAP_CURVE_COLUMNS >= len(panels):
            axes.tick_params(axis="x", labelbottom=True)
    for axes in grid[len(panels):]:
        axes.axis("off")
    grid[0].set_xlim(0, 1)
    grid[0].set_xticks(GAP_CURVE_X_TICKS, labels=[f"{tick:g}" for tick in GAP_CURVE_X_TICKS])
    top.supxlabel(GAP_CURVE_X_LABEL, color=TEXT_COLOR)
    top.supylabel(GAP_CURVE_Y_LABEL, color=TEXT_COLOR)
    if free:
        grid[len(panels)].legend(handles=handles, loc="center", frameon=False)
    else:
        footer.legend(handles=handles, loc="upper center", ncols=min(LEGEND_COLUMNS, len(handles)), frameon=False)
    if note:
        footer.text(0.5, 0, note, ha="center", va="bottom", fontsize=NOTE_SIZE, color=TEXT_COLOR)
    return figure


def gap_curve_pair(sources: dict, gap_rows: dict, other: str, sample: str, distances: list) -> Figure:
    """Gap curves of the raw density on exactly the rows another source scores and of that source, per distance."""
    _check_gap_rows(sources, gap_rows, sample, distances)
    raw, source = sources[RAW], sources[other]
    same = _same_rows(gap_rows["rows"][RAW], gap_rows["rows"][other], source["name"])
    raw_label = f"{raw['name']} on the same rows"
    panels = []
    for distance in distances:
        u = _scored_positions(source, gap_rows["rows"][other], sample, distance)
        line = _inside_line(source, sample, distance)
        panels.append({"distance": distance, "rows": int(line["rows"]), "effective_rows": float(line["effective_rows"]),
                       "curves": [(raw_label, _positions(same, distance), raw["style"]),
                                  (source["name"], u, source["style"])]})
    title = f"Gap curve: raw and {source['name']}, same rows, {_window_text(source['spec'])}"
    return _gap_curve_figure(panels, title, "", confidence_level(sources), _level_text(source["spec"]))


def gap_curve_grid(sources: dict, gap_rows: dict, sample: str, distances: list) -> Figure:
    """Gap curves of every source on the rows it covers, one panel per distance, with the ranges of the raw rows."""
    _check_gap_rows(sources, gap_rows, sample, distances)
    raw = sources[RAW]
    panels = []
    for distance in distances:
        curves = [(source["name"], _scored_positions(source, gap_rows["rows"][key], sample, distance), source["style"])
                  for key, source in sources.items()]
        line = _inside_line(raw, sample, distance)
        panels.append({"distance": distance, "rows": int(line["rows"]), "effective_rows": float(line["effective_rows"]),
                       "curves": curves})
    window = _window_text(raw["spec"])
    title = f"Gap curves: {raw['name']}, {window}" if len(sources) == 1 else f"Gap curves of every density, {window}"
    note = _fewer_rows_note(sources, sample, distances)
    return _gap_curve_figure(panels, title, note, confidence_level(sources), _level_text(raw["spec"]))


def _gap_curve_column(source: dict, frame, sample: str, distances: list, level: float, buckets: int) -> pd.DataFrame:
    """One source at each distance: rows, the gap at each bucket edge, the largest gap and the whole-curve range."""
    edges = np.arange(1, buckets) / buckets
    keys, parts = [], []
    for distance in distances:
        u = _scored_positions(source, frame, sample, distance)
        effective_rows = float(_inside_line(source, sample, distance)["effective_rows"])
        point = gap_curve.point_half_widths(edges, effective_rows, level)
        whole = gap_curve.curve_half_width(effective_rows, level)
        largest = gap_curve.largest_gap(u)
        keys.append((distance, ROWS_LABEL))
        parts.append({COUNT: u.size})
        for edge, gap, half in zip(edges, gap_curve.gaps(u, edges), point):
            keys.append((distance, GAP_CURVE_EDGE_LABEL.format(edge=edge)))
            parts.append({ESTIMATE: gap, MISSES: abs(gap) > half})
        keys += [(distance, GAP_CURVE_LARGEST_LABEL), (distance, GAP_CURVE_RANGE_LABEL)]
        parts += [{ESTIMATE: largest, MISSES: largest > whole}, {ESTIMATE: whole, MISSES: False}]
    index = pd.MultiIndex.from_tuples(keys, names=[DISTANCE_INDEX, BLOCK_INDEX])
    return pd.DataFrame(parts, index=index, columns=[COUNT, ESTIMATE, MISSES])


def gap_curve_table_values(sources: dict, gap_rows: dict, sample: str, distances: list) -> pd.DataFrame:
    """Rows, the gap at each bucket edge, the largest gap and the whole-curve range per distance, by source."""
    _check_gap_rows(sources, gap_rows, sample, distances)
    level, buckets = confidence_level(sources), sources[RAW]["spec"]["chart_buckets"]
    values = pd.concat({source["name"]: _gap_curve_column(source, gap_rows["rows"][key], sample, distances, level,
                                                          buckets)
                        for key, source in sources.items()}, axis=1)
    return _ordered(values, [source["name"] for source in sources.values()])


def gap_curve_table(sources: dict, gap_rows: dict, sample: str, distances: list):
    """The gap at each bucket edge, the largest gap and the whole-curve range of every source, marked where outside."""
    caption = _caption(f"Gap at the bucket edges, {sample} sample, {_window_text(sources[RAW]['spec'])}",
                       _fewer_rows_note(sources, sample, distances))
    return _styled(gap_curve_table_values(sources, gap_rows, sample, distances), caption)


def correction_panels(sources: dict, correction: str, sample: str, last_distance: int, core_distances: list) -> Figure:
    """Three measures of one other source against the raw density on the same rows, and its gain, at every distance."""
    source, raw = sources[correction], sources[RAW]
    spec, level = source["spec"], _level_text(source["spec"])
    raw_label = f"{raw['name']} on the same rows"
    title = f"{source['name']} against raw, same rows, {_window_text(spec)}"
    figure, panel, axes_list = _frame(FOUR_PANEL_SIZE_INCHES, title, 2, 2)
    cut = []
    for axes, measure in zip(axes_list, PAIR_MEASURES):
        entries = [
            _measure_entry(raw, source["baseline"], raw_label, measure, sample, last_distance, core_distances, True),
            _measure_entry(source, source["lines"], source["name"], measure, sample, last_distance, core_distances,
                           True),
        ]
        right = _right_value(source["lines"], sample, measure, source["name"])
        cut += _panel(axes, entries, measure, right, RIGHT_LABEL, last_distance, core_distances, level)
    gain = _curve(_gain_lines(source, sample), last_distance, core_distances, f"{source['name']} gain")
    cut += _panel(axes_list[3], [(source["name"], gain, source["style"], True)], GAIN, 0.0, NO_GAIN_LABEL,
                  last_distance, core_distances, level)
    _set_note(figure, panel, cut)
    _legend(figure, axes_list)
    return figure


def side_by_side_panels(sources: dict, sample: str, last_distance: int, core_distances: list) -> Figure:
    """Four measures of every source over the distances; only the raw band is shaded."""
    spec, level = sources[RAW]["spec"], _level_text(sources[RAW]["spec"])
    title = f"All densities side by side, {_window_text(spec)}"
    figure, panel, axes_list = _frame(FOUR_PANEL_SIZE_INCHES, title, 2, 2)
    cut = []
    for axes, measure in zip(axes_list, CURVE_MEASURES):
        entries = [_measure_entry(source, source["lines"], source["name"], measure, sample, last_distance,
                                  core_distances, key == RAW) for key, source in sources.items()]
        right = _right_value(sources[RAW]["lines"], sample, measure, sources[RAW]["name"])
        cut += _panel(axes, entries, measure, right, RIGHT_LABEL, last_distance, core_distances, level)
    _set_note(figure, panel, cut)
    _legend(figure, axes_list)
    return figure


def gain_curves(sources: dict, sample: str, last_distance: int, core_distances: list) -> Figure:
    """The gain of each other source over the raw density at every distance, with its band."""
    spec, level = sources[RAW]["spec"], _level_text(sources[RAW]["spec"])
    title = f"Log score gain over raw, {_window_text(spec)}"
    figure, panel, (axes,) = _frame(ONE_PANEL_SIZE_INCHES, title, 1, 1)
    entries = [(source["name"], _curve(_gain_lines(source, sample), last_distance, core_distances, source["name"]),
                source["style"], True) for source in _others(sources)]
    cut = _panel(axes, entries, GAIN, 0.0, NO_GAIN_LABEL, last_distance, core_distances, level)
    _set_note(figure, panel, cut)
    _legend(figure, [axes])
    return figure


def head_to_head_curves(sources: dict, benchmark: str, sample: str, last_distance: int,
                        core_distances: list) -> Figure:
    """The gain of the raw density and each correction over the benchmark at every distance, with bands."""
    source = _benchmark(sources, benchmark)
    spec, level = source["spec"], _level_text(source["spec"])
    title = f"Log score gain over the {source['name']}, {_window_text(spec)}"
    figure, panel, (axes,) = _frame(ONE_PANEL_SIZE_INCHES, title, 1, 1)
    entries = [(name, _curve(indexed, last_distance, core_distances, f"{name} over the {source['name']}"), style, True)
               for name, (indexed, style) in _over_benchmark(sources, benchmark, sample).items()]
    cut = _panel(axes, entries, GAIN, 0.0, NO_GAIN_LABEL, last_distance, core_distances, level)
    _set_note(figure, panel, cut)
    _legend(figure, [axes])
    return figure


def _one_row(frame, root: str, expiration: str, label: str):
    """The one row of frame with this root and expiration; raise when there is not exactly one."""
    match = frame[(frame["root"] == root) & (frame["expiration"] == expiration)]
    if len(match) != 1:
        raise ValueError(f"{label}: {len(match)} stored rows with root {root} and expiration {expiration}")
    return match.iloc[0]


def density_case(output_dir, evaluation_name: str, source_run: str, sources: dict, distance: int) -> dict:
    """The expiry of the density section, with its slice, raw row and each correction's row and parameters in force.

    It is the latest trade date in the sources' window with a strict raw row at distance, a close, and a corrected
    position under every correction.
    """
    spec = sources[RAW]["spec"]
    start, end = spec["block_start"], spec["block_end"]
    at_distance = [("sessions_to_expiry", "==", distance)]
    roots = store.raw_roots(output_dir, evaluation_name, source_run)
    raw_rows = _quietly(evaluation_store.load_rows, output_dir, evaluation_name, store.raw_source_name(source_run),
                        roots, start, end, filters=at_distance)
    key_columns = ["root", "asof_date", "expiration"]
    keys = raw_rows.loc[raw_rows["in_strict"].astype(bool) & raw_rows["close"].notna(), key_columns]
    corrected = {}
    # a benchmark has no parameters in force; garch.case adds it to the case
    for key in [key for key, source in sources.items() if source["kind"] == CORRECTION]:
        corrected[key] = _quietly(store.load_rows, output_dir, evaluation_name, source_run, key, roots, start, end,
                                  filters=at_distance)
        keys = keys.merge(corrected[key].loc[corrected[key]["u"].notna(), key_columns])
    if keys.empty:
        raise ValueError(f"no trade date from {start} to {end} has a strict row at distance {distance} with a close "
                         f"and a corrected position under every correction")
    day = keys["asof_date"].max()
    latest = keys[keys["asof_date"] == day]
    if len(latest) != 1:
        raise ValueError(f"{day} has {len(latest)} expiries at distance {distance}")
    root, expiration = latest["root"].iloc[0], latest["expiration"].iloc[0]
    label = f"{root} trade date {day}, expiration {expiration}"
    # the slice of the chosen row's own root
    slices = _quietly(rnd_store.load_slices, output_dir, source_run, root, day, day)
    case = {
        "root": root, "distance": distance, "asof_date": day, "expiration": expiration,
        "slice": _one_row(slices, root, expiration, f"{label}, slices"),
        "raw_row": _one_row(raw_rows[raw_rows["asof_date"] == day], root, expiration, f"{label}, raw rows"),
        "position_clip": spec["position_clip"], "raw": {"name": sources[RAW]["name"], "style": RAW_STYLE},
        "corrections": {},
    }
    for key, rows in corrected.items():
        found = _quietly(density.parameters_in_force, output_dir, evaluation_name, source_run, key, roots, day,
                         expiration)
        case["corrections"][key] = {
            "name": sources[key]["name"], "style": sources[key]["style"], **found,
            "row": _one_row(rows[rows["asof_date"] == day], root, expiration, f"{label}, {key} rows"),
        }
    return case


def case_part(case: dict, keys) -> dict:
    """A copy of the density case with only the corrections of keys, in that order; the raw density stays."""
    keys = list(keys)
    unknown = [key for key in keys if key not in case["corrections"]]
    if unknown:
        raise ValueError(f"the case holds no correction {unknown}; it holds {list(case['corrections'])}")
    if case.get("benchmarks"):
        raise ValueError("take the part before a benchmark joins the case; garch.case adds the benchmark")
    return {**case, "corrections": {key: case["corrections"][key] for key in keys}}


def case_values(case: dict) -> pd.DataFrame:
    """Trade date, expiration, distance, forward, spot and close of the expiry, as one line."""
    raw_row = case["raw_row"]
    values = [case["asof_date"], case["expiration"], int(raw_row["sessions_to_expiry"]), int(raw_row["calendar_days"]),
              float(raw_row["forward"]), float(raw_row["spot"]), float(raw_row["close"])]
    return pd.DataFrame([values], columns=CASE_COLUMNS, index=pd.Index([case["root"]], name="Root"))


def case_line(case: dict):
    """The expiry the density section shows: trade date, expiration, forward, spot and close."""
    caption = f"The expiry: {case['root']}, trade date {case['asof_date']}, {case['distance']} trading days"
    formats = {column: f"{{:.{PRICE_DECIMALS}f}}" for column in CASE_COLUMNS[4:]}
    return case_values(case).style.format(formats).set_caption(caption).set_table_styles(CAPTION_STYLE)


def _quantile_columns(points: dict) -> dict:
    """The 5%, 50% and 95% points of a summary by their column names."""
    return {column: points[name] for name, column in POINT_COLUMNS.items()}


def strike_grid(slice_row) -> np.ndarray:
    """GRID_POINTS strikes over DENSITY_RANGE times the log range from q01 to q99, as the density run's panel."""
    k = np.linspace(DENSITY_RANGE * np.log(slice_row["q01"]), DENSITY_RANGE * np.log(slice_row["q99"]), GRID_POINTS)
    return slice_row["forward"] * np.exp(k)


def rebuilt_values(slice_row, row, params, method_name: str, position_clip: float) -> dict:
    """The corrected q_forward and q_spot, and u and log_density when closed, rebuilt from the slice and the curve."""
    values = dict.fromkeys(GUARDED_COLUMNS, np.nan)
    values["q_forward"] = float(density.corrected_distribution(slice_row, params, method_name, slice_row["forward"]))
    if np.isfinite(row["spot"]):
        values["q_spot"] = float(density.corrected_distribution(slice_row, params, method_name, row["spot"]))
    if not np.isfinite(row["close"]):
        return values
    raw_log_density = np.log(rnd_store.density_from_row(slice_row, row["close"]))
    if method_name == store.POWER_METHOD:
        # the tilt reads the close off its own distribution, with no clip, as in the stored rows
        values["u"] = float(density.corrected_distribution(slice_row, params, method_name, row["close"]))
        # corrected log density = raw log density plus the tilt's log gain at the close
        values["log_density"] = float(raw_log_density + power.log_density_gain(slice_row, params, row["close"]))
        return values
    method = METHODS[method_name]
    # the raw position is clipped before the curve is applied, as in the stored rows
    clipped = np.clip(rnd_store.distribution_from_row(slice_row, row["close"]), position_clip, 1 - position_clip)
    values["u"] = float(method.distribution(clipped, params))
    # corrected log density = raw log density plus the curve's log density at the clipped raw position
    values["log_density"] = float(raw_log_density + method.log_density(clipped, params))
    return values


def raw_values(slice_row, row) -> dict:
    """The raw q_forward and q_spot rebuilt from the slice."""
    values = {"q_forward": float(rnd_store.distribution_from_row(slice_row, slice_row["forward"])), "q_spot": np.nan}
    if np.isfinite(row["spot"]):
        values["q_spot"] = float(rnd_store.distribution_from_row(slice_row, row["spot"]))
    return values


def density_values(case: dict) -> pd.DataFrame:
    """One line per density: fit date and parameters in force, chances, points, and the close's position and score."""
    slice_row, raw_row, clip = case["slice"], case["raw_row"], case["position_clip"]
    strikes = strike_grid(slice_row)
    raw = raw_values(slice_row, raw_row)
    raw_log_density = float(np.log(rnd_store.density_from_row(slice_row, raw_row["close"])))
    raw_points = density.quantiles(strikes, rnd_store.distribution_from_row(slice_row, strikes),
                                   list(density.LEVELS.values()))
    lines = {case["raw"]["name"]: {
        FIT_DATE_COLUMN: None, **{CHANCE_COLUMNS[name]: raw[name] for name in CHANCE_COLUMNS},
        **_quantile_columns(dict(zip(density.LEVELS, (float(value) for value in raw_points)))),
        POSITION_COLUMN: float(rnd_store.distribution_from_row(slice_row, raw_row["close"])),
        LOG_DENSITY_COLUMN: raw_log_density, DENSITY_GAIN_COLUMN: np.nan,
    }}
    for correction in case["corrections"].values():
        method_name, params = correction["method"], correction["params"]
        rebuilt = rebuilt_values(slice_row, raw_row, params, method_name, clip)
        points = density.summary(slice_row, params, method_name, strikes)[density.CORRECTED]
        lines[correction["name"]] = {
            FIT_DATE_COLUMN: correction["fit_date"],
            **{PARAM_LABELS[name]: value for name, value in zip(density.param_names(method_name), params)},
            **{CHANCE_COLUMNS[name]: rebuilt[name] for name in CHANCE_COLUMNS}, **_quantile_columns(points),
            POSITION_COLUMN: rebuilt["u"], LOG_DENSITY_COLUMN: rebuilt["log_density"],
            DENSITY_GAIN_COLUMN: rebuilt["log_density"] - raw_log_density,
        }
    benchmarks = case.get("benchmarks", {})
    for benchmark in benchmarks.values():
        at_close = benchmark["at_close"]
        lines[benchmark["name"]] = {
            FIT_DATE_COLUMN: benchmark["fit_date"], PERSISTENCE_COLUMN: benchmark["persistence"],
            VOLATILITY_COLUMN: benchmark["volatility_percent"],
            **{CHANCE_COLUMNS[name]: at_close[name] for name in CHANCE_COLUMNS},
            **_quantile_columns(benchmark["points"]), POSITION_COLUMN: at_close["u"],
            LOG_DENSITY_COLUMN: at_close["log_density"], DENSITY_GAIN_COLUMN: at_close["log_density"] - raw_log_density,
        }
    params = [PARAM_LABELS[name] for correction in case["corrections"].values()
              for name in density.param_names(correction["method"])]
    benchmark_params = [PERSISTENCE_COLUMN, VOLATILITY_COLUMN] if benchmarks else []
    columns = [FIT_DATE_COLUMN, *dict.fromkeys(params), *benchmark_params, *CHANCE_COLUMNS.values(),
               *POINT_COLUMNS.values(), POSITION_COLUMN, LOG_DENSITY_COLUMN, DENSITY_GAIN_COLUMN]
    return pd.DataFrame.from_dict(lines, orient="index")[columns].rename_axis(SOURCE_INDEX)


def density_table(case: dict):
    """One line per density of the expiry."""
    values = density_values(case)
    formats = {column: f"{{:.{DECIMALS}f}}" for column in values.columns}
    formats.update({column: f"{{:.{LEVEL_DECIMALS}f}}" for column in POINT_COLUMNS.values()})
    if PARAM_LABELS["price_of_risk"] in formats:
        formats[PARAM_LABELS["price_of_risk"]] = f"{{:.{PRICE_OF_RISK_DECIMALS}f}}"
    formats[FIT_DATE_COLUMN] = str
    caption = f"Every density of the expiry, {case['root']} trade date {case['asof_date']}"
    return values.style.format(formats, na_rep="").set_caption(caption).set_table_styles(CAPTION_STYLE)


def density_curves(case: dict) -> Figure:
    """Every density of the case against the index level, with forward, spot and close."""
    slice_row, raw_row = case["slice"], case["raw_row"]
    strikes = strike_grid(slice_row)
    title = f"Densities of the {case['root']} expiry {case['expiration']}, trade date {case['asof_date']}"
    figure, _, (axes,) = _frame(DENSITY_SIZE_INCHES, title, 1, 1)
    curves = {case["raw"]["name"]: (rnd_store.density_from_row(slice_row, strikes), case["raw"]["style"])}
    for correction in case["corrections"].values():
        curves[correction["name"]] = (density.corrected_density(slice_row, correction["params"], correction["method"],
                                                                strikes), correction["style"])
    benchmarks = case.get("benchmarks", {})
    for benchmark in benchmarks.values():
        if not np.array_equal(benchmark["strikes"], strikes):
            raise ValueError(f"{benchmark['name']}: its density is not on the strike grid of the case's slice")
        curves[benchmark["name"]] = (benchmark["density"], benchmark["style"])
    for name, (values, style) in curves.items():
        axes.plot(strikes, values, color=style["color"], linestyle=style["linestyle"], linewidth=LINE_WIDTH, label=name)
    levels = {"forward": float(raw_row["forward"]), "spot": float(raw_row["spot"]), "close": float(raw_row["close"])}
    for name, level in levels.items():
        axes.axvline(level, color=GUIDE_COLOR, linewidth=GUIDE_WIDTH, linestyle=LEVEL_STYLES[name],
                     label=f"{name} {level:.{PRICE_DECIMALS}f}")
    axes.set_ylim(bottom=0)
    _style(axes, "index level (index points)", "Density (per index point)")
    _legend(figure, [axes])
    return figure
