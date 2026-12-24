"""Readable tables and figures of the stored study results: frames in, a Styler or a Figure out, in the style of
review/compare.py. Each density keeps the name and style of the sources dict it is shown with."""
import numpy as np
import pandas as pd
from matplotlib.figure import Figure
from scipy import stats

from correction import store as correction_store
from evaluation import measures
from review import compare
from study import risk_price, run_events, run_pooled, run_risk_price, store

# the value of no difference for each kind of cell; a band that leaves it out is marked
NO_GAIN = 0.0
EVEN_ODDS = 0.5
RIGHT_RATIO = 1.0
# mix weights lie on a grid of steps of 0.01, stored with float tails such as 0.8300000000000001
WEIGHT_DECIMALS = 2
# the gain of the best mix is often below 0.0005, which three decimals would show as 0
MIX_GAIN_DECIMALS = 4
# premiums in percent per year: 100 times a log return per year
PERCENT = 100.0
PERCENT_DECIMALS = 2

# table labels
GROUP_COLUMNS = "Distances (trading days)"
WEIGHT_LABEL = "Weight on the density"
MIX_GAIN_LABEL = "Gain of the best mix"
EFFECTIVE_ROWS_LABEL = "Effective rows"
DETECTABLE_LABEL = "Detectable centre error"
KIND_INDEX = "Kind"
GROUP_INDEX = "Group"
KIND_LABELS = {risk_price.ALL: "All rows", risk_price.DISTANCE_KIND: "Distance", risk_price.BUCKET: "Bucket",
               risk_price.VOLATILITY: "Volatility group"}
TRADE_DATES_LABEL = "Trade dates"
RISK_AVERSION_LABEL = "Risk aversion"
LIMIT_LABEL = "At search limit"
SHARPE_LABEL = "Sharpe ratio"
YEARS_LABEL = "Years"
IMPLIED_LABEL = "Implied (% per year)"
REALISED_LABEL = "Realised (% per year)"
GAP_LABEL = "Gap (% per year)"
LEVEL_COLUMNS = "Level (ATM standard deviations)"
HAPPENED_LABEL = "What happened"

# figures
TWO_PANEL_SIZE_INCHES = (12, 5.2)
EVENT_SIZE_INCHES = (13, 5.2)
MARKER_SIZE = 5
CAP_SIZE = 3
# one marker per density, by its place in sources
MARKERS = ("o", "s", "^", "D", "v", "P", "X")
# densities sit side by side around each level, this far apart in level units, so their bands do not cover each other
DODGE = 0.09
PANEL_TITLES = {risk_price.BUCKET: "Distance buckets", risk_price.VOLATILITY: "Volatility groups"}
GROUP_X_LABELS = {risk_price.BUCKET: "distance bucket (trading days)",
                  risk_price.VOLATILITY: "volatility group, 1 the lowest"}
RISK_AVERSION_Y_LABEL = r"risk aversion $\gamma$ (unitless)"
METHOD_LABELS = {risk_price.POWER: "Power tilt", risk_price.SHARPE: "Sharpe shift"}
PRICE_X_LABELS = {risk_price.POWER: r"risk aversion $\gamma$ (unitless)",
                  risk_price.SHARPE: r"Sharpe ratio $\lambda$ (per year)"}
GAIN_Y_LABEL = "log score gain over raw (unitless)"
LEVEL_X_LABEL = "level (ATM standard deviations)"
GAP_Y_LABEL = "happened minus priced (share)"
NO_GAP_LABEL = "0: priced right"


def study_block(output_dir, evaluation_name: str, source_run: str, study_name: str, window) -> dict:
    """The stored block of a study for window, (start, end): {"spec": its args, "tables": {file name: frame}}."""
    return store.load_block(output_dir, evaluation_name, store.folder_name(source_run, study_name), window)


def _window_text(block: dict) -> str:
    """The trade dates of a study block as 'start to end', from its spec."""
    start, end = block["spec"]["block"]
    return f"{start} to {end}"


def heading(blocks: list) -> str:
    """One line per study block: study name, window, its draws, block length, seed and level, all from its spec."""
    lines = []
    for block in blocks:
        spec = block["spec"]
        # the event odds have no bootstrap; their bands are the t bands of evaluation.measures
        if "draws" in spec:
            bands = f"{spec['draws']} draws, blocks of {spec['block_sessions']} sessions, seed {spec['seed']}"
        else:
            bands = "t bands widened for overlap"
        lines.append(f"{spec['study_name']}, {_window_text(block)}: {bands}, {spec['confidence_level']:.0%} level.")
    return "\n".join(lines)


def _stored_name(key: str, source_run: str) -> str:
    """The name a density has in the study tables: the raw density by its source folder, the others by run name."""
    return correction_store.raw_source_name(source_run) if key == compare.RAW else key


def _check_window(block: dict, sources: dict) -> None:
    """Raise unless the block covers the trade dates of the sources' raw block, so a table never mixes windows."""
    spec = sources[compare.RAW]["spec"]
    shown = [str(spec["block_start"]), str(spec["block_end"])]
    if [str(day) for day in block["spec"]["block"]] != shown:
        raise ValueError(f"{block['spec']['study_name']} block {_window_text(block)} does not match the sources "
                         f"block {shown[0]} to {shown[1]}")


def _check_held(sources: dict, keys: list, held, source_run: str, label: str) -> None:
    """Raise naming every density of keys whose stored name the table lacks."""
    names = set(held)
    missing = [f"{sources[key]['name']} ({_stored_name(key, source_run)})" for key in keys
               if _stored_name(key, source_run) not in names]
    if missing:
        raise ValueError(f"{label} holds no lines for {', '.join(missing)}")


def _held_keys(sources: dict, held, source_run: str, label: str) -> list:
    """The keys of sources whose stored name the table holds, in sources order; raise when it holds none."""
    names = set(held)
    keys = [key for key in sources if _stored_name(key, source_run) in names]
    if not keys:
        raise ValueError(f"{label} holds none of the densities {[source['name'] for source in sources.values()]}")
    return keys


def _one_line(lines: pd.DataFrame, label: str) -> dict:
    """The only line of lines as a dict; raise unless there is exactly one."""
    if len(lines) != 1:
        raise ValueError(f"{label}: expected one stored line, found {len(lines)}")
    return lines.iloc[0].to_dict()


def _band_cell(estimate, low, high, decimals: int, right=None, scale: float = 1.0) -> tuple:
    """(text, marked) of 'estimate (low to high)', marked when right is given and the band leaves it out."""
    estimate, low, high = scale * estimate, scale * low, scale * high
    text = f"{estimate:.{decimals}f} ({low:.{decimals}f} to {high:.{decimals}f})"
    return text, right is not None and bool(low > scale * right or high < scale * right)


def _count_cell(value) -> tuple:
    """(text, marked) of a count."""
    return str(int(value)), False


def _number_cell(value, decimals: int) -> tuple:
    """(text, marked) of a number with no band."""
    return f"{value:.{decimals}f}", False


def _styled(cells: dict, index: pd.Index, caption: str, columns_name: str = None):
    """The table of {row: {column: (text, marked)}}: a marked cell ends in MISS_MARK and is shaded as compare shades
    it; columns_name, if given, names the columns."""
    rows = list(cells.values())
    columns = list(rows[0])
    if any(list(row) != columns for row in rows):
        raise ValueError(f"{caption}: the lines of the table hold different columns")
    texts = pd.DataFrame([[row[column][0] for column in columns] for row in rows], index=index)
    marks = pd.DataFrame([[row[column][1] for column in columns] for row in rows], index=index, dtype=bool)
    header = (pd.MultiIndex.from_tuples(columns) if isinstance(columns[0], tuple)
              else pd.Index(columns, name=columns_name))
    texts.columns = marks.columns = header
    shown = texts.where(~marks, texts + compare.MISS_MARK)
    shades = pd.DataFrame(np.where(marks, compare.MISS_SHADE, ""), index=index, columns=header)
    return shown.style.apply(lambda _: shades, axis=None).set_caption(caption).set_table_styles(compare.CAPTION_STYLE)


def _source_index(sources: dict, keys: list) -> pd.Index:
    """The display names of keys, as the index of a table with one line per density."""
    return pd.Index([sources[key]["name"] for key in keys], name=compare.SOURCE_INDEX)


def _range_text(low, high) -> str:
    """A range of distances as text, e.g. '1 to 5'."""
    return f"{int(low)} to {int(high)}"


def _pooled_cells(block: dict, sources: dict, source_run: str, other: str, parts: tuple, right: float) -> tuple:
    """(cells, index): parts of each density of sources but other against other, one column per distance group."""
    _check_window(block, sources)
    if other not in sources:
        raise ValueError(f"{other!r} is not among the sources {list(sources)}")
    table = block["tables"][run_pooled.GAIN_FILE]
    against = table[table["other"] == _stored_name(other, source_run)]
    keys = [key for key in sources if key != other]
    _check_held(sources, keys, against["this"], source_run,
                f"{run_pooled.GAIN_FILE} against the {sources[other]['name']}")
    cells = {}
    for key in keys:
        lines = against[against["this"] == _stored_name(key, source_run)]
        estimate, low, high = parts
        cells[key] = {_range_text(line["distance_low"], line["distance_high"]):
                      _band_cell(line[estimate], line[low], line[high], compare.DECIMALS, right)
                      for line in lines.to_dict("records")}
    return cells, _source_index(sources, keys)


def pooled_table(block: dict, sources: dict, source_run: str, other: str):
    """The pooled log score gain of each other density over other, one column per distance group, with its band."""
    cells, index = _pooled_cells(block, sources, source_run, other, ("estimate", "band_low", "band_high"), NO_GAIN)
    caption = (f"Pooled gain over {sources[other]['name']}, {block['spec']['sample']} sample, "
               f"{_window_text(block)}")
    return _styled(cells, index, caption, GROUP_COLUMNS)


def _benchmark_key(sources: dict) -> str:
    """The key of the one benchmark among the sources; raise unless there is exactly one."""
    keys = [key for key, source in sources.items() if source["kind"] == compare.BENCHMARK]
    if len(keys) != 1:
        raise ValueError(f"the sources must hold exactly one benchmark, found {keys}")
    return keys[0]


def win_table(block: dict, sources: dict, source_run: str, benchmark: str):
    """The share of rows where each other density beats the benchmark at the close, with its band."""
    if benchmark != _benchmark_key(sources):
        raise ValueError(f"{benchmark!r} is not the benchmark of the sources")
    cells, index = _pooled_cells(block, sources, source_run, benchmark, ("win_rate", "win_low", "win_high"),
                                 EVEN_ODDS)
    caption = (f"Win rate against the {sources[benchmark]['name']}, {block['spec']['sample']} sample, "
               f"{_window_text(block)}")
    return _styled(cells, index, caption, GROUP_COLUMNS)


def mix_table(block: dict, sources: dict, source_run: str):
    """The best weight of each option-implied density in a mix with the benchmark, then that mix's gain over the
    density alone, one column per distance group."""
    _check_window(block, sources)
    benchmark = _benchmark_key(sources)
    table = block["tables"][run_pooled.MIX_FILE]
    against = table[table["benchmark"] == _stored_name(benchmark, source_run)]
    keys = [key for key, source in sources.items() if source["kind"] != compare.BENCHMARK]
    _check_held(sources, keys, against["density"], source_run,
                f"{run_pooled.MIX_FILE} with the {sources[benchmark]['name']}")
    cells = {}
    for key in keys:
        lines = against[against["density"] == _stored_name(key, source_run)].to_dict("records")
        weights = {(WEIGHT_LABEL, _range_text(line["distance_low"], line["distance_high"])):
                   _band_cell(line["weight"], line["weight_low"], line["weight_high"], WEIGHT_DECIMALS)
                   for line in lines}
        gains = {(MIX_GAIN_LABEL, _range_text(line["distance_low"], line["distance_high"])):
                 _number_cell(line["mix_gain"], MIX_GAIN_DECIMALS) for line in lines}
        cells[key] = {**weights, **gains}
    caption = (f"Mix weight with the {sources[benchmark]['name']}, {block['spec']['sample']} sample, "
               f"{_window_text(block)}")
    return _styled(cells, _source_index(sources, keys), caption)


def _centre_lines(source: dict, sample: str, distances: list) -> pd.DataFrame:
    """The stored centre lines of a raw source, all rows of the split, at distances in order."""
    lines = source["lines"]
    chosen = lines[(lines["sample"] == sample) & (lines["split"] == measures.ALL)
                   & (lines["measure"] == compare.CENTRE)].set_index("distance")
    if chosen.index.has_duplicates:
        raise ValueError(f"{source['name']}: centre lines repeat a distance")
    missing = [distance for distance in distances if distance not in chosen.index]
    if missing:
        raise ValueError(f"{source['name']}: no centre line for sample {sample!r} at distances {missing}")
    return chosen.loc[list(distances)]


def detectable_table(raw_sources: list, sample: str, distances: list):
    """Rows, effective rows and the smallest centre error the band can tell from 0 if the density were right, at each
    distance, one column block per raw source."""
    cells = {distance: {} for distance in distances}
    for source in raw_sources:
        if source["kind"] != compare.RAW:
            raise ValueError(f"{source['name']} is not a raw source")
        spec = source["spec"]
        window = f"{spec['block_start']} to {spec['block_end']}"
        if (window, compare.ROWS_LABEL) in cells[distances[0]]:
            raise ValueError(f"two raw sources cover the same window {window}")
        # z is standard normal if the density is right, so its mean has spread 1 over the square root of the rows
        quantile = stats.norm.ppf(1 - (1 - spec["confidence_level"]) / 2)
        for distance, line in _centre_lines(source, sample, distances).iterrows():
            cells[distance][(window, compare.ROWS_LABEL)] = _count_cell(line["rows"])
            cells[distance][(window, EFFECTIVE_ROWS_LABEL)] = _number_cell(line["effective_rows"], 0)
            cells[distance][(window, DETECTABLE_LABEL)] = _number_cell(
                quantile / np.sqrt(line["effective_rows"]), compare.DECIMALS)
    caption = f"Smallest centre error the band detects, {sample} sample"
    return _styled(cells, pd.Index(distances, name=compare.DISTANCE_INDEX), caption)


def _group_label(kind: str, group: str, spec: dict) -> str:
    """A group of the price of risk study as shown: all distances and buckets as ranges, others as stored."""
    if kind == risk_price.ALL:
        return _range_text(spec["distance_buckets"][0][0], spec["distance_buckets"][-1][1])
    if kind == risk_price.BUCKET:
        return _range_text(*group.split("-"))
    return str(group)


def price_by_group_table(block: dict):
    """Every group of the price of risk study: rows, trade dates, risk aversion and Sharpe ratio with their bands."""
    spec = block["spec"]
    cells = {}
    for line in block["tables"][run_risk_price.PRICE_FILE].to_dict("records"):
        label = (KIND_LABELS[line["group_kind"]], _group_label(line["group_kind"], line["group"], spec))
        cells[label] = {
            compare.ROWS_LABEL: _count_cell(line["rows"]),
            TRADE_DATES_LABEL: _count_cell(line["trade_dates"]),
            RISK_AVERSION_LABEL: _band_cell(line["risk_aversion"], line["risk_aversion_low"],
                                            line["risk_aversion_high"], compare.PRICE_OF_RISK_DECIMALS),
            LIMIT_LABEL: ("yes" if line["at_search_limit"] else "no", False),
            SHARPE_LABEL: _band_cell(line["sharpe"], line["sharpe_low"], line["sharpe_high"],
                                     compare.PRICE_OF_RISK_DECIMALS),
        }
    index = pd.MultiIndex.from_tuples(list(cells), names=[KIND_INDEX, GROUP_INDEX])
    caption = f"Price of risk by group, {spec['sample']} sample, {_window_text(block)}"
    return _styled(cells, index, caption)


def _frame(size: tuple, title: str, columns: int, sharey: bool) -> tuple:
    """A figure with a title and one row of panels; returns (figure, flat axes)."""
    figure = Figure(figsize=size, layout="constrained")
    figure.suptitle(title, fontsize=compare.TITLE_SIZE, color=compare.TEXT_COLOR)
    return figure, figure.subplots(1, columns, sharey=sharey, squeeze=False).ravel()


def _style(axes, x_label: str, y_label: str) -> None:
    """Axis labels, a light grid behind the data and no top or right frame."""
    axes.set_xlabel(x_label, color=compare.TEXT_COLOR)
    axes.set_ylabel(y_label, color=compare.TEXT_COLOR)
    axes.grid(color=compare.GRID_COLOR, linewidth=compare.GRID_WIDTH)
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
    figure.legend(handles, labels, loc="outside lower center", ncols=min(compare.LEGEND_COLUMNS, len(labels)),
                  frameon=False)


def _all_rows_line(block: dict) -> dict:
    """The price of risk line of all rows."""
    table = block["tables"][run_risk_price.PRICE_FILE]
    return _one_line(table[table["group_kind"] == risk_price.ALL], f"{run_risk_price.PRICE_FILE} all rows")


def _error_bars(axes, positions, estimate, low, high, color: str, marker: str, label: str) -> None:
    """Estimates as points with their bands as bars."""
    estimate, low, high = (np.asarray(values, dtype=float) for values in (estimate, low, high))
    axes.errorbar(positions, estimate, yerr=[estimate - low, high - estimate], fmt=marker, color=color,
                  ecolor=color, elinewidth=compare.GUIDE_WIDTH, capsize=CAP_SIZE, markersize=MARKER_SIZE,
                  label=label)


def price_by_group_bars(block: dict) -> Figure:
    """The risk aversion of each distance bucket and volatility group with its band, against that of all rows."""
    spec = block["spec"]
    table = block["tables"][run_risk_price.PRICE_FILE]
    whole = _all_rows_line(block)["risk_aversion"]
    level = f"{spec['confidence_level']:.0%}"
    title = f"Risk aversion by group, {spec['sample']} sample, {_window_text(block)}"
    figure, axes_list = _frame(TWO_PANEL_SIZE_INCHES, title, 2, True)
    for number, (axes, kind) in enumerate(zip(axes_list, (risk_price.BUCKET, risk_price.VOLATILITY))):
        chosen = table[table["group_kind"] == kind]
        if chosen.empty:
            raise ValueError(f"{run_risk_price.PRICE_FILE} holds no {kind} groups")
        positions = np.arange(len(chosen))
        _error_bars(axes, positions, chosen["risk_aversion"], chosen["risk_aversion_low"],
                    chosen["risk_aversion_high"], compare.TEXT_COLOR, "o", f"risk aversion with its {level} band")
        axes.axhline(whole, color=compare.GUIDE_COLOR, linewidth=compare.GUIDE_WIDTH, linestyle="dashed",
                     label=f"all rows: {whole:.{compare.PRICE_OF_RISK_DECIMALS}f}")
        axes.set_xticks(positions, labels=[_group_label(kind, group, spec) for group in chosen["group"]])
        # half a slot of room at each end, so the first and last bands do not sit on the frame
        axes.set_xlim(positions[0] - 0.5, positions[-1] + 0.5)
        axes.set_title(PANEL_TITLES[kind], color=compare.TEXT_COLOR)
        _style(axes, GROUP_X_LABELS[kind], RISK_AVERSION_Y_LABEL if number == 0 else "")
    _legend(figure, axes_list)
    return figure


def gain_by_price_curves(block: dict) -> Figure:
    """The mean log score gain of all rows at every price of risk, power tilt and Sharpe shift, with its band."""
    spec = block["spec"]
    gains = block["tables"][run_risk_price.GAIN_FILE]
    whole = _all_rows_line(block)
    best = {risk_price.POWER: whole["risk_aversion"], risk_price.SHARPE: whole["sharpe"]}
    level = f"{spec['confidence_level']:.0%}"
    title = f"Gain by price of risk, {spec['sample']} sample, {_window_text(block)}"
    figure, axes_list = _frame(TWO_PANEL_SIZE_INCHES, title, 2, False)
    for axes, method in zip(axes_list, (risk_price.POWER, risk_price.SHARPE)):
        chosen = gains[(gains["method"] == method) & (gains["group_kind"] == risk_price.ALL)
                       & (gains["group"] == risk_price.ALL)].sort_values("price_of_risk")
        if chosen.empty:
            raise ValueError(f"{run_risk_price.GAIN_FILE} holds no {method} curve of all rows")
        axes.fill_between(chosen["price_of_risk"], chosen["gain_low"], chosen["gain_high"], color=compare.TEXT_COLOR,
                          alpha=compare.BAND_ALPHA, linewidth=0, label=f"{level} band")
        axes.plot(chosen["price_of_risk"], chosen["gain"], color=compare.TEXT_COLOR, linewidth=compare.LINE_WIDTH,
                  label="mean gain, all rows")
        axes.axvline(best[method], color=compare.GUIDE_COLOR, linewidth=compare.GUIDE_WIDTH, linestyle="dashed",
                     label=f"{METHOD_LABELS[method]} estimate: {best[method]:.{compare.PRICE_OF_RISK_DECIMALS}f}")
        axes.set_title(METHOD_LABELS[method], color=compare.TEXT_COLOR)
        _style(axes, PRICE_X_LABELS[method], GAIN_Y_LABEL)
    _legend(figure, axes_list)
    return figure


def _moment_table(block: dict, sources: dict, source_run: str, file_name: str) -> tuple:
    """(table, keys): a moments table of the block and the keys of sources it holds, in sources order."""
    _check_window(block, sources)
    table = block["tables"][file_name]
    return table, _held_keys(sources, table["density"], source_run, file_name)


def premium_table(block: dict, sources: dict, source_run: str):
    """Implied and realised premium of all rows and their gap with its band, one line per density the table holds."""
    table, keys = _moment_table(block, sources, source_run, run_risk_price.PREMIUM_FILE)
    whole = table[table["group_kind"] == risk_price.ALL]
    cells = {}
    for key in keys:
        line = _one_line(whole[whole["density"] == _stored_name(key, source_run)], f"{sources[key]['name']} premium")
        cells[key] = {
            compare.ROWS_LABEL: _count_cell(line["rows"]),
            YEARS_LABEL: _number_cell(line["years"], 0),
            IMPLIED_LABEL: _number_cell(PERCENT * line["implied"], PERCENT_DECIMALS),
            REALISED_LABEL: _number_cell(PERCENT * line["realised"], PERCENT_DECIMALS),
            GAP_LABEL: _band_cell(line["gap"], line["gap_low"], line["gap_high"], PERCENT_DECIMALS, NO_GAIN, PERCENT),
        }
    caption = f"Premium per year, all rows, {block['spec']['sample']} sample, {_window_text(block)}"
    return _styled(cells, _source_index(sources, keys), caption)


def variance_ratio_table(block: dict, sources: dict, source_run: str):
    """The variance ratio of each distance bucket and of all rows with its band, one line per density the table
    holds."""
    table, keys = _moment_table(block, sources, source_run, run_risk_price.VARIANCE_FILE)
    spec = block["spec"]
    shown = pd.concat([table[table["group_kind"] == risk_price.BUCKET], table[table["group_kind"] == risk_price.ALL]])
    cells = {}
    for key in keys:
        lines = shown[shown["density"] == _stored_name(key, source_run)].to_dict("records")
        cells[key] = {_group_label(line["group_kind"], line["group"], spec):
                      _band_cell(line["ratio"], line["ratio_low"], line["ratio_high"], compare.DECIMALS, RIGHT_RATIO)
                      for line in lines}
    caption = f"Variance ratio by group, {spec['sample']} sample, {_window_text(block)}"
    return _styled(cells, _source_index(sources, keys), caption, GROUP_COLUMNS)


def _level_text(level) -> str:
    """A level as shown: -2, -1, 0, +1, +2."""
    return f"+{int(level)}" if level > 0 else str(int(level))


def _event_lines(block: dict, sources: dict, source_run: str, distance: int, sample: str) -> dict:
    """{key: lines at each level of the spec, indexed by level} of every density of sources at one distance."""
    table = block["tables"][run_events.EVENTS_FILE]
    chosen = table[(table["sample"] == sample) & (table["distance"] == distance)]
    label = f"{run_events.EVENTS_FILE}, sample {sample}, distance {distance}"
    _check_held(sources, list(sources), chosen["density"], source_run, label)
    levels = list(block["spec"]["levels"])
    found = {}
    for key in sources:
        lines = chosen[chosen["density"] == _stored_name(key, source_run)].set_index("level")
        missing = [level for level in levels if level not in lines.index]
        if missing or lines.index.has_duplicates:
            raise ValueError(f"{label}: {sources[key]['name']} lacks levels {missing} or repeats one")
        found[key] = lines.loc[levels]
    return found


def events_table(block: dict, sources: dict, source_run: str, distance: int, sample: str):
    """The priced chance of ending at or below each level, one line per density, then the share that did."""
    _check_window(block, sources)
    found = _event_lines(block, sources, source_run, distance, sample)
    first_key = next(iter(found))
    first = found[first_key]
    for key, lines in found.items():
        # one line of what happened is right only when every density holds the same rows
        same = (np.array_equal(lines["rows"].to_numpy(), first["rows"].to_numpy())
                and np.array_equal(lines["happened"].to_numpy(), first["happened"].to_numpy()))
        if not same:
            raise ValueError(f"at distance {distance}, {sources[key]['name']} and {sources[first_key]['name']} hold "
                             f"different rows or outcomes; one line of what happened cannot serve both")
    cells = {sources[key]["name"]: {_level_text(level): _number_cell(chance, compare.DECIMALS)
                                    for level, chance in lines["priced"].items()} for key, lines in found.items()}
    cells[HAPPENED_LABEL] = {_level_text(level): _number_cell(share, compare.DECIMALS)
                             for level, share in first["happened"].items()}
    index = pd.Index(list(cells), name=compare.SOURCE_INDEX)
    caption = f"Chance below each level, distance {distance}, {sample} sample, {_window_text(block)}"
    return _styled(cells, index, caption, LEVEL_COLUMNS)


def event_gaps(block: dict, sources: dict, source_run: str, distances: list, sample: str) -> Figure:
    """Happened minus priced at each level with its band, one panel per distance, one marker per density."""
    _check_window(block, sources)
    if len(sources) > len(MARKERS):
        raise ValueError(f"at most {len(MARKERS)} densities have a marker, got {len(sources)}")
    levels = np.asarray(block["spec"]["levels"], dtype=float)
    offsets = (np.arange(len(sources)) - (len(sources) - 1) / 2) * DODGE
    title = f"Happened minus priced by level, {sample} sample, {_window_text(block)}"
    figure, axes_list = _frame(EVENT_SIZE_INCHES, title, len(distances), True)
    for number, (axes, distance) in enumerate(zip(axes_list, distances)):
        found = _event_lines(block, sources, source_run, distance, sample)
        for (key, lines), offset, marker in zip(found.items(), offsets, MARKERS):
            _error_bars(axes, levels + offset, lines["gap"], lines["band_low"], lines["band_high"],
                        sources[key]["style"]["color"], marker, sources[key]["name"])
        axes.axhline(0.0, color=compare.GUIDE_COLOR, linewidth=compare.GUIDE_WIDTH, linestyle="dashed",
                     label=NO_GAP_LABEL)
        axes.set_xticks(levels, labels=[_level_text(level) for level in levels])
        axes.set_title(f"distance {distance}", color=compare.TEXT_COLOR)
        _style(axes, LEVEL_X_LABEL, GAP_Y_LABEL if number == 0 else "")
    _legend(figure, axes_list)
    return figure
