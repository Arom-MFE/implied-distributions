"""Readable tables and figures of the benchmark's stored settings, fits and daily state: frames in, a Styler or a Figure
out. Every volatility is per session."""
import contextlib
import io
import math

import numpy as np
import pandas as pd
from matplotlib.dates import DateFormatter, YearLocator
from matplotlib.figure import Figure

from garch import store
from review import compare

VALUE_COLUMN = "Value"
SETTING_INDEX = "Setting"
WHOLE_HISTORY = "every return from the first close"
FIT_DATE_INDEX = "Fit date"
PARAMETER_NAMES = ("mu", "omega", "alpha", "gamma", "beta", "kappa")
PERSISTENCE_COLUMN = "persistence"
LONG_RUN_COLUMN = "Long-run volatility (% per session)"
HALF_LIFE_COLUMN = "Half-life (sessions)"
RETURNS_COLUMN = "Returns used"
# volatility in percent: 100 times the square root of a variance in return units squared
PERCENT = 100.0
# the half-life of a variance shock is ln HALF / ln persistence
HALF = 0.5
# mu and omega are small numbers, shown in scientific form
SMALL_FORMAT = "{:.3e}"
PARAMETER_FORMAT = "{:.4f}"
VOLATILITY_FORMAT = "{:.3f}"
HALF_LIFE_FORMAT = "{:.1f}"

# figures, in the look of review/corrections.py
PATH_SIZE_INCHES = (12, 5.4)
PANEL_COLUMNS = 3
PANEL_WIDTH_INCHES = 12
PANEL_HEIGHT_INCHES = 2.9
# room for the title, the note and the axis labels of the parameter figure
FRAME_HEIGHT_INCHES = 1.6
LINE_WIDTH = 1.8
GUIDE_WIDTH = 1.0
GRID_WIDTH = 0.6
TITLE_SIZE = 13
# a date tick every few years, so the year labels of a small panel never run together
YEARS_PER_TICK = 2
FIT_DATE_LABEL = "fit date"
TRADE_DATE_LABEL = "trade date"
# the parameter panels: the fits column, or the long-run volatility, with the y axis label of each
PATH_PANELS = (
    ("alpha", "alpha (unitless)"),
    ("gamma", "gamma (unitless)"),
    ("beta", "beta (unitless)"),
    (PERSISTENCE_COLUMN, "persistence (unitless)"),
    (LONG_RUN_COLUMN, "long-run volatility (% per session)"),
)

CAPTION_STYLE = [{"selector": "caption", "props": "caption-side: top; text-align: left; padding-bottom: 6px"}]


def _quietly(load, *args):
    """load(*args) with the line the storage loaders print kept out of the output."""
    # fits are stored on fit dates only, so that line lists every other session as having no file by design
    with contextlib.redirect_stdout(io.StringIO()):
        return load(*args)


def _window_text(window_spec: dict) -> str:
    """The fit window of the settings in words."""
    sessions = window_spec["window_sessions"]
    return WHOLE_HISTORY if sessions is None else f"the latest {sessions} returns"


def settings_table(source: dict):
    """The settings of the benchmark, read from its block's stored spec, with plain names."""
    spec = source["spec"]
    values = {
        "Series (symbol/name)": f"{spec['series_symbol']}/{spec['series_name']}",
        "First close": spec["first_close"],
        "First fit date": spec["first_fit_date"],
        "Refit": spec["refit"],
        "Fit window": _window_text(spec),
        "Shocks": spec["shocks"],
        "Paths": str(spec["paths"]),
        "Seed": str(spec["seed"]),
        "Density grid step (bandwidths)": f"{spec['density_grid_step']:g}",
    }
    frame = pd.DataFrame({VALUE_COLUMN: pd.Series(values)}).rename_axis(SETTING_INDEX)
    caption = f"Settings of the {source['name']}, read from its stored spec"
    return frame.style.set_caption(caption).set_table_styles(CAPTION_STYLE)


def load_fits(output_dir, source: dict, window) -> pd.DataFrame:
    """The benchmark's stored fits with fit dates in window, (start, end); raise when there are none."""
    spec = source["spec"]
    fits = _quietly(store.load_fits, output_dir, spec["run_name"], spec["series_symbol"], *window)
    if fits.empty:
        raise ValueError(f"{source['name']}: no stored fit from {window[0]} to {window[1]}")
    return fits


def load_daily(output_dir, source: dict, window) -> pd.DataFrame:
    """The benchmark's stored daily state with trade dates in window, (start, end); raise when there is none."""
    spec = source["spec"]
    daily = _quietly(store.load_daily, output_dir, spec["run_name"], spec["series_symbol"], *window)
    if daily.empty:
        raise ValueError(f"{source['name']}: no stored daily state from {window[0]} to {window[1]}")
    return daily


def _long_run_volatility(variance):
    """Long-run volatility per session in percent from the long-run variance."""
    return PERCENT * np.sqrt(np.asarray(variance, dtype=float))


def _yearly(fits) -> pd.DataFrame:
    """The first fit of each calendar year and the latest fit, in fit date order."""
    ordered = fits.sort_values("fit_date").reset_index(drop=True)
    keep = ~pd.to_datetime(ordered["fit_date"]).dt.year.duplicated().to_numpy()
    keep[-1] = True
    return ordered[keep]


def fits_values(fits) -> pd.DataFrame:
    """Parameters, persistence, long-run volatility, half-life and returns used of the yearly fits, read as stored."""
    chosen = _yearly(fits)
    persistence = chosen[PERSISTENCE_COLUMN].to_numpy(dtype=float)
    values = {name: chosen[name].to_numpy(dtype=float) for name in PARAMETER_NAMES}
    values.update({
        PERSISTENCE_COLUMN: persistence,
        LONG_RUN_COLUMN: _long_run_volatility(chosen["long_run_variance"]),
        HALF_LIFE_COLUMN: math.log(HALF) / np.log(persistence),
        RETURNS_COLUMN: chosen["returns"].to_numpy(dtype=int),
    })
    return pd.DataFrame(values, index=pd.Index(chosen["fit_date"], name=FIT_DATE_INDEX))


def fits_table(fits, source: dict):
    """The benchmark's fits on the first fit date of each calendar year and on the latest fit date."""
    values = fits_values(fits)
    formats = {name: PARAMETER_FORMAT for name in (*PARAMETER_NAMES, PERSISTENCE_COLUMN)}
    formats.update({"mu": SMALL_FORMAT, "omega": SMALL_FORMAT, LONG_RUN_COLUMN: VOLATILITY_FORMAT,
                    HALF_LIFE_COLUMN: HALF_LIFE_FORMAT})
    dates = sorted(fits["fit_date"])
    caption = f"Yearly fits of the {source['name']}, {dates[0]} to {dates[-1]}"
    return values.style.format(formats).set_caption(caption).set_table_styles(CAPTION_STYLE)


def _date_axis(axes) -> None:
    """Dates on x, labelled by year every YEARS_PER_TICK years."""
    axes.xaxis.set_major_locator(YearLocator(YEARS_PER_TICK))
    axes.xaxis.set_major_formatter(DateFormatter("%Y"))


def _style(axes, x_label: str, y_label: str) -> None:
    """Axis labels, a light grid behind the data and no top or right frame."""
    axes.set_xlabel(x_label, color=compare.TEXT_COLOR)
    axes.set_ylabel(y_label, color=compare.TEXT_COLOR)
    axes.grid(color=compare.GRID_COLOR, linewidth=GRID_WIDTH)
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
    figure.legend(handles, labels, loc="outside lower center", ncols=len(labels), frameon=False)


def parameter_paths(fits, source: dict) -> Figure:
    """alpha, gamma, beta, persistence and long-run volatility of the benchmark over its fit dates, a panel each."""
    ordered = fits.sort_values("fit_date")
    dates = pd.to_datetime(ordered["fit_date"])
    series = {name: ordered[name].to_numpy(dtype=float) for name, _ in PATH_PANELS if name != LONG_RUN_COLUMN}
    series[LONG_RUN_COLUMN] = _long_run_volatility(ordered["long_run_variance"])
    rows = math.ceil(len(PATH_PANELS) / PANEL_COLUMNS)
    figure = Figure(figsize=(PANEL_WIDTH_INCHES, PANEL_HEIGHT_INCHES * rows + FRAME_HEIGHT_INCHES),
                    layout="constrained")
    figure.suptitle(f"Parameters of the {source['name']} over its fit dates", fontsize=TITLE_SIZE,
                    color=compare.TEXT_COLOR)
    panel = figure.subfigures()
    axes_grid = panel.subplots(rows, PANEL_COLUMNS, squeeze=False, sharex=True).ravel()
    for axes, (name, label) in zip(axes_grid, PATH_PANELS):
        axes.plot(dates, series[name], color=source["style"]["color"], linewidth=LINE_WIDTH)
        axes.set_title(label.split(" (")[0], color=compare.TEXT_COLOR)
        _date_axis(axes)
        _style(axes, "", label)
        axes.tick_params(axis="x", labelbottom=True)
    for axes in axes_grid[len(PATH_PANELS):]:
        axes.set_visible(False)
    panel.supxlabel(FIT_DATE_LABEL, color=compare.TEXT_COLOR)
    return figure


def volatility_path(daily, fits, source: dict) -> Figure:
    """Next-session volatility of the benchmark at every trade date, and the long-run volatility of the fit in force."""
    ordered = daily.sort_values("asof_date")
    long_run = dict(zip(fits["fit_date"], _long_run_volatility(fits["long_run_variance"])))
    missing = sorted(set(ordered["fit_date"]) - set(long_run))
    if missing:
        raise ValueError(f"the daily state uses {len(missing)} fit(s) not among the fits given, from {missing[0]}; "
                         f"load the fits over a window that starts at or before {missing[0]}")
    dates = pd.to_datetime(ordered["asof_date"])
    first, last = ordered["asof_date"].iloc[0], ordered["asof_date"].iloc[-1]
    figure = Figure(figsize=PATH_SIZE_INCHES, layout="constrained")
    figure.suptitle(f"Next-session volatility of the {source['name']}, {first} to {last}",
                    fontsize=TITLE_SIZE, color=compare.TEXT_COLOR)
    panel = figure.subfigures()
    axes = panel.subplots()
    axes.plot(dates, _long_run_volatility(ordered["next_variance"]), color=source["style"]["color"],
              linewidth=LINE_WIDTH, label="next-session volatility")
    axes.plot(dates, ordered["fit_date"].map(long_run), color=compare.GUIDE_COLOR, linewidth=GUIDE_WIDTH,
              linestyle="dashed", drawstyle="steps-post", label="long-run volatility of the fit in force")
    axes.set_ylim(bottom=0)
    _date_axis(axes)
    _style(axes, TRADE_DATE_LABEL, "volatility (% per session)")
    _legend(figure, [axes])
    return figure
