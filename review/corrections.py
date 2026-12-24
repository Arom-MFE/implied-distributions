"""Readable tables and figures of one correction's stored settings and fits: frames in, a pandas Styler or a Figure out."""
import math

import pandas as pd
from matplotlib.dates import DateFormatter, YearLocator
from matplotlib.figure import Figure
from scipy.stats import norm

from correction import store
from correction.methods import METHODS
from correction.normal import fit as normal_fit
from review import regression
from rnd.pipeline import OK

# settings shown for each method, in table order, with their plain names
BETA_SETTINGS = {
    "training_sample": "Training sample",
    "refit": "Refit",
    "first_fit_date": "First fit date",
    "max_distance": "Largest distance with a curve (trading days)",
    "pool_from_distance": "Distances above this pool nearby distances (trading days)",
    "pool_share": "Share of the distance pooled on each side",
    "min_training_windows": "Fewest training windows for a fit",
    "min_training_rows": "Fewest training rows for a fit",
    "position_clip": "c: u kept at least this far from 0 and 1",
}
NORMAL_SETTINGS = {
    "centre_variables": "Variables in the shift, besides theta_0",
    "width_variables": "Variables in the stretch, besides the level",
    "training_sample": "Training sample",
    "refit": "Refit",
    "first_fit_date": "First fit date",
    "warm_up_fits": "Warm-up fits: fitted, not used",
    "min_training_rows": "Fewest training rows for a fit",
    "sessions_per_year": "Sessions per year in the shift scale",
    "vol_reference_distance": "vol: the expiry nearest this distance (trading days)",
    "move_sessions": "move: sessions back",
    "position_clip": "c: u kept at least this far from 0 and 1",
}
# every key a tilt run can save; a run saves only those its method and kind of price use
TILT_SETTINGS = {
    "price_of_risk": "Price of risk",
    "refit": "Refit",
    "first_fit_date": "First fit date",
    "cap": "Cap of the tilt",
    "sessions_per_year": "Sessions per year in the shift scale",
    "training_sample": "Training sample",
    "min_training_rows": "Fewest training rows for a fit",
    "search_limit": "Largest price of risk searched",
    "search_step": "Step of the price of risk search",
    "position_clip": "c: u kept at least this far from 0 and 1",
}
TILT_METHODS = (store.POWER_METHOD, store.SHARPE_METHOD)
SETTINGS = {"beta": BETA_SETTINGS, "normal": NORMAL_SETTINGS, **{method: TILT_SETTINGS for method in TILT_METHODS}}
FLOOR_LABEL = "floor: smallest squared residual in the stretch regression, fixed in the code"
NO_VARIABLES = "none"
PARAM_LABELS = {"shape_low": "Low-end shape a", "shape_high": "High-end shape b"}
VALUE_COLUMN = "Value"
SETTING_INDEX = "Setting"
CURVE_COLUMNS = ["Pool of distances", "Training rows", "Status"]
DISTANCE_INDEX = "Distance (trading days)"
DECIMALS = 3
# stored prices of risk are grid values with float tails, such as 6.8500000000000005
PRICE_OF_RISK_DECIMALS = 2
FIT_DATE_INDEX = "Fit date"
PRICE_COLUMNS = {"status": "Status", "training_rows": "Training rows", "price_of_risk": "Price of risk",
                 "training_gain": "Training gain"}

# figures
PATH_SIZE_INCHES = (12, 5.4)
PANEL_COLUMNS = 3
PANEL_WIDTH_INCHES = 12
PANEL_HEIGHT_INCHES = 2.9
# room for the title, the note and the axis labels of the coefficient figure
FRAME_HEIGHT_INCHES = 1.6
LINE_WIDTH = 1.8
GUIDE_WIDTH = 1.0
GRID_WIDTH = 0.6
BAND_ALPHA = 0.18
TITLE_SIZE = 13
TEXT_COLOR = "#0b0b0b"
GUIDE_COLOR = "#52514e"
GRID_COLOR = "#e4e3df"
# the distances of a shape path are told apart by line style, all in the correction's own colour
DISTANCE_STYLES = ("solid", "dashed", "dotted")
NO_CORRECTION_SHAPE = 1.0
NO_CHANGE_LEVEL = 1.0
FIT_DATE_LABEL = "fit date"
# a fit date tick every few years, so the year labels of a small panel never run together
YEARS_PER_TICK = 2
PRICE_LABELS = {store.POWER_METHOD: "price of risk", store.SHARPE_METHOD: "price of risk (annual Sharpe ratio)"}
# a reference label sits at the right end of its line, in axes fraction
REFERENCE_LABEL_X = 0.995
REFERENCE_LABEL_SIZE = 9

CAPTION_STYLE = [{"selector": "caption", "props": "caption-side: top; text-align: left; padding-bottom: 6px"}]


def _setting_text(value) -> str:
    """A stored setting as text: a variable list by its names, a number in its shortest form."""
    if isinstance(value, list):
        return ", ".join(regression.TERM_LABELS[name] for name in value) if value else NO_VARIABLES
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _price_text(value) -> str:
    """A price of risk as text: a number to PRICE_OF_RISK_DECIMALS decimals, a word such as learned as it is."""
    return value if isinstance(value, str) else f"{value:.{PRICE_OF_RISK_DECIMALS}f}"


def settings_table(source: dict):
    """The settings of one correction, read from its stored spec, with plain names."""
    spec = source["spec"]
    if spec["method"] not in SETTINGS:
        raise ValueError(f"{source['name']}: no settings table for method {spec['method']!r}; known: {list(SETTINGS)}")
    shown = SETTINGS[spec["method"]]
    if spec["method"] in TILT_METHODS:
        shown = {key: label for key, label in shown.items() if key in spec}
    values = {label: _price_text(spec[key]) if key == "price_of_risk" else _setting_text(spec[key])
              for key, label in shown.items()}
    if spec["method"] == "normal":
        values[FLOOR_LABEL] = f"{normal_fit.RESIDUAL_FLOOR:g}"
    frame = pd.DataFrame({VALUE_COLUMN: pd.Series(values)}).rename_axis(SETTING_INDEX)
    caption = f"Settings of the {source['name']}, read from its stored spec"
    return frame.style.set_caption(caption).set_table_styles(CAPTION_STYLE)


def _ok_curves(curves, distance: int) -> pd.DataFrame:
    """The ok curves of one distance in fit date order; raise when there are none."""
    chosen = curves[(curves["distance"] == distance) & (curves["status"] == OK)].sort_values("fit_date")
    if chosen.empty:
        raise ValueError(f"no curve with status {OK!r} at distance {distance}")
    return chosen


def curves_at(curves, source: dict, distances: list):
    """The two shapes of the beta curve at each distance on the latest stored fit date."""
    last = curves["fit_date"].max()
    latest = curves[curves["fit_date"] == last].set_index("distance")
    missing = [distance for distance in distances if distance not in latest.index]
    if missing:
        raise ValueError(f"no curve on fit date {last} at distances {missing}")
    chosen = latest.loc[list(distances)]
    names = list(METHODS[source["spec"]["method"]].PARAM_NAMES)
    frame = pd.DataFrame({
        CURVE_COLUMNS[0]: [f"{low} to {high}" for low, high in zip(chosen["pool_low"], chosen["pool_high"])],
        CURVE_COLUMNS[1]: chosen["training_rows"].astype(int),
        **{PARAM_LABELS[name]: chosen[name] for name in names},
        CURVE_COLUMNS[2]: chosen["status"],
    }, index=pd.Index(distances, name=DISTANCE_INDEX))
    caption = f"{source['name']} shapes at fit date {last}, core distances"
    styler = frame.style.format({PARAM_LABELS[name]: f"{{:.{DECIMALS}f}}" for name in names})
    return styler.set_caption(caption).set_table_styles(CAPTION_STYLE)


def _date_axis(axes) -> None:
    """Fit dates on x, labelled by year every YEARS_PER_TICK years."""
    axes.xaxis.set_major_locator(YearLocator(YEARS_PER_TICK))
    axes.xaxis.set_major_formatter(DateFormatter("%Y"))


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
    figure.legend(handles, labels, loc="outside lower center", ncols=len(labels), frameon=False)


def shape_paths(curves, source: dict, distances: list) -> Figure:
    """Both shapes of the beta curve over the fit dates, one line per distance; ok curves only."""
    if len(distances) > len(DISTANCE_STYLES):
        raise ValueError(f"at most {len(DISTANCE_STYLES)} distances fit one figure, got {distances}")
    names = list(METHODS[source["spec"]["method"]].PARAM_NAMES)
    figure = Figure(figsize=PATH_SIZE_INCHES, layout="constrained")
    figure.suptitle(f"Shapes of the {source['name']} over the fit dates", fontsize=TITLE_SIZE, color=TEXT_COLOR)
    panel = figure.subfigures()
    panels = panel.subplots(1, len(names), squeeze=False)[0]
    for axes, name in zip(panels, names):
        for distance, line_style in zip(distances, DISTANCE_STYLES):
            chosen = _ok_curves(curves, distance)
            axes.plot(pd.to_datetime(chosen["fit_date"]), chosen[name], color=source["style"]["color"],
                      linestyle=line_style, linewidth=LINE_WIDTH, label=f"distance {distance}")
        axes.axhline(NO_CORRECTION_SHAPE, color=GUIDE_COLOR, linewidth=GUIDE_WIDTH, linestyle="dashed",
                     label="1: no correction")
        axes.set_title(PARAM_LABELS[name], color=TEXT_COLOR)
        _date_axis(axes)
        _style(axes, FIT_DATE_LABEL, f"{PARAM_LABELS[name]} (unitless)")
    _legend(figure, panels)
    return figure


def _coefficient_panel(axes, fits, column: str, critical: float, color: str) -> None:
    """One coefficient over the fit dates, its interval shaded from the stored overlap error, and a zero line."""
    dates = pd.to_datetime(fits["fit_date"])
    coefficient, error = fits[column], fits[column + normal_fit.ERROR_SUFFIX]
    axes.fill_between(dates, coefficient - critical * error, coefficient + critical * error, color=color,
                      alpha=BAND_ALPHA, linewidth=0, label="interval")
    axes.plot(dates, coefficient, color=color, linewidth=LINE_WIDTH, label="coefficient")
    axes.axhline(0, color=GUIDE_COLOR, linewidth=GUIDE_WIDTH, linestyle="dashed", label="0, or 1 for the level")


def _level_panel(axes, fits, color: str) -> None:
    """The level over the fit dates, which has no standard error, and a line at 1."""
    axes.plot(pd.to_datetime(fits["fit_date"]), fits[normal_fit.LEVEL], color=color, linewidth=LINE_WIDTH,
              label="coefficient")
    axes.axhline(NO_CHANGE_LEVEL, color=GUIDE_COLOR, linewidth=GUIDE_WIDTH, linestyle="dashed",
                 label="0, or 1 for the level")


def coefficient_paths(fits, source: dict) -> Figure:
    """Every coefficient and the level of a state correction over the fit dates in force, one small panel each."""
    spec = source["spec"]
    in_force = fits[fits["status"] == OK].sort_values("fit_date")
    if in_force.empty:
        raise ValueError(f"{source['name']}: no fit with status {OK!r}")
    level = spec["confidence_level"]
    # the critical value that table in correction/regression.py uses for its interval
    critical = norm.ppf(0.5 + level / 2)
    panels = [(step, term) for step in normal_fit.STEPS for term in normal_fit.terms(step, spec)]
    rows = math.ceil((len(panels) + 1) / PANEL_COLUMNS)
    figure = Figure(figsize=(PANEL_WIDTH_INCHES, PANEL_HEIGHT_INCHES * rows + FRAME_HEIGHT_INCHES),
                    layout="constrained")
    figure.suptitle(f"{source['name']} coefficients over the fit dates in force", fontsize=TITLE_SIZE,
                    color=TEXT_COLOR)
    panel = figure.subfigures()
    axes_grid = panel.subplots(rows, PANEL_COLUMNS, squeeze=False, sharex=True).ravel()
    color = source["style"]["color"]
    for axes, (step, term) in zip(axes_grid, panels):
        _coefficient_panel(axes, in_force, normal_fit.column(step, term), critical, color)
        axes.set_title(f"{regression.REGRESSION_NAMES[step]}: {regression.term_label(step, term)}", color=TEXT_COLOR)
    level_axes = axes_grid[len(panels)]
    _level_panel(level_axes, in_force, color)
    level_axes.set_title(f"{regression.REGRESSION_NAMES[normal_fit.WIDTH]}: level", color=TEXT_COLOR)
    used = list(axes_grid[:len(panels) + 1])
    for axes in used:
        _date_axis(axes)
        _style(axes, "", "")
        axes.tick_params(axis="x", labelbottom=True)
    for axes in axes_grid[len(panels) + 1:]:
        axes.set_visible(False)
    panel.supxlabel(FIT_DATE_LABEL, color=TEXT_COLOR)
    panel.supylabel("coefficient (unitless)", color=TEXT_COLOR)
    _legend(figure, used)
    return figure


def price_of_risk_table(fits, source: dict):
    """A tilt correction's fits on the first fit date of each calendar year and on the last fit date."""
    if fits.empty:
        raise ValueError(f"{source['name']}: no stored fit")
    ordered = fits.sort_values("fit_date")
    years = pd.to_datetime(ordered["fit_date"]).dt.year
    chosen = ordered[~years.duplicated() | (ordered["fit_date"] == ordered["fit_date"].max())]
    frame = chosen.set_index("fit_date")[list(PRICE_COLUMNS)].rename(columns=PRICE_COLUMNS)
    frame = frame.rename_axis(FIT_DATE_INDEX)
    formats = {PRICE_COLUMNS["price_of_risk"]: f"{{:.{PRICE_OF_RISK_DECIMALS}f}}",
               PRICE_COLUMNS["training_gain"]: f"{{:.{DECIMALS}f}}"}
    caption = f"{source['name']} price of risk by year, plus the last fit"
    return frame.style.format(formats, na_rep="").set_caption(caption).set_table_styles(CAPTION_STYLE)


def price_of_risk_path(fits, source: dict, reference: list) -> Figure:
    """A tilt correction's price of risk over the fit dates in force; reference holds (label, value) lines."""
    method = source["spec"]["method"]
    if method not in PRICE_LABELS:
        raise ValueError(f"{source['name']}: no price of risk path for method {method!r}; known: {list(PRICE_LABELS)}")
    in_force = fits[fits["status"] == OK].sort_values("fit_date")
    if in_force.empty:
        raise ValueError(f"{source['name']}: no fit with status {OK!r}")
    figure = Figure(figsize=PATH_SIZE_INCHES, layout="constrained")
    figure.suptitle(f"{source['name']}: price of risk by fit date", fontsize=TITLE_SIZE, color=TEXT_COLOR)
    axes = figure.subfigures().subplots()
    style = source["style"]
    # each price stays in force from its fit date to the next
    axes.step(pd.to_datetime(in_force["fit_date"]), in_force["price_of_risk"], where="post", color=style["color"],
              linestyle=style["linestyle"], linewidth=LINE_WIDTH, label="price of risk in force")
    for label, value in reference:
        axes.axhline(value, color=GUIDE_COLOR, linewidth=GUIDE_WIDTH, linestyle="dashed")
        # x in axes fraction, y in data units, so the label stays on its line at the right end
        axes.text(REFERENCE_LABEL_X, value, label, transform=axes.get_yaxis_transform(), ha="right", va="bottom",
                  color=GUIDE_COLOR, fontsize=REFERENCE_LABEL_SIZE)
    _date_axis(axes)
    _style(axes, FIT_DATE_LABEL, PRICE_LABELS[method])
    _legend(figure, [axes])
    return figure
