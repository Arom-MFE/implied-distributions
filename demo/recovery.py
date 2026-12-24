"""The demo's fitted densities against the true ones: one row per expiry, a table by distance and a figure."""
import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from datapull import trading_calendar
from demo import market
from rnd import pipeline, plots, store

PANEL_COLUMNS = 4
PANEL_SIZE_INCHES = (3.6, 3.0)
# a density panel spans the strikes between these two true probabilities
SHOWN_PROBABILITIES = (0.001, 0.999)
GRID_POINTS = 4000


def _differences(row, close: float, distance: int, settings: dict) -> dict:
    """Largest distance between fitted and true distribution over the day's strikes, and forward over close minus 1."""
    if row["status"] != pipeline.OK:
        return {"largest_probability_difference": np.nan, "forward_over_close_minus_1": np.nan}
    strike = market.strikes(close, settings)
    gap = store.distribution_from_row(row, strike) - market.true_distribution(strike, close, distance, settings)
    return {"largest_probability_difference": np.abs(gap).max(), "forward_over_close_minus_1": row["forward"] / close - 1}


def _distance(row) -> int:
    """Sessions from a slices row's trade date to its expiry."""
    return trading_calendar.sessions_to_expiry(row["asof_date"], row["expiration"], row["settle"])


def by_expiry(slices, path: pd.Series, settings: dict) -> pd.DataFrame:
    """One row per stored expiry; the two differences are missing where the fit is not ok."""
    lines = []
    for _, row in slices.iterrows():
        close, distance = path[row["asof_date"]], _distance(row)
        lines.append({
            "asof_date": row["asof_date"], "expiration": row["expiration"], "distance": distance,
            "status": row["status"], "valid": row["valid"], "close": close, "forward": row["forward"],
            **_differences(row, close, distance, settings),
        })
    return pd.DataFrame(lines)


def by_distance(expiries) -> pd.DataFrame:
    """Expiries, how many are ok and valid, and the size of the differences, one line per distance."""
    lines = expiries.assign(ok=expiries["status"] == pipeline.OK,
                            forward_gap=expiries["forward_over_close_minus_1"].abs())
    return lines.groupby("distance").agg(
        expiries=("ok", "size"), ok=("ok", "sum"), valid=("valid", "sum"),
        median_probability_difference=("largest_probability_difference", "median"),
        largest_probability_difference=("largest_probability_difference", "max"),
        largest_forward_difference=("forward_gap", "max"),
    ).reset_index()


def _panel(axes, row, close: float, settings: dict) -> None:
    """The true density of one expiry and, where the fit is ok, the fitted one, against strike over close."""
    distance = _distance(row)
    strike = np.linspace(*(share * close for share in settings["strike_range"]), GRID_POINTS)
    chance = market.true_distribution(strike, close, distance, settings)
    strike = strike[(chance >= SHOWN_PROBABILITIES[0]) & (chance <= SHOWN_PROBABILITIES[1])]
    # per unit of strike over close, so a density per index point is multiplied by the close
    axes.plot(strike / close, close * market.true_density(strike, close, distance, settings), color=plots.QUOTE_COLOR,
              linewidth=plots.LINE_WIDTH, label="true")
    if row["status"] == pipeline.OK:
        axes.plot(strike / close, close * store.density_from_row(row, strike), color=plots.FIT_COLOR,
                  linewidth=plots.LINE_WIDTH, linestyle="dashed", label="fitted")
    axes.set_ylim(bottom=0)
    axes.set_title(f"{distance} session{'s' if distance > 1 else ''}, {row['status']}", color=plots.TEXT_COLOR)
    plots.style_axes(axes, "strike over close", "density")
    axes.legend(frameon=False)


def density_figure(slices, path: pd.Series, settings: dict, file_path) -> None:
    """Draw every expiry of the last trade date of slices, one panel each, and save the figure as file_path."""
    day = slices["asof_date"].max()
    chosen = slices[slices["asof_date"] == day]
    row_count = math.ceil(len(chosen) / PANEL_COLUMNS)
    width, height = PANEL_SIZE_INCHES
    figure, panels = plt.subplots(row_count, PANEL_COLUMNS, squeeze=False,
                                  figsize=(width * PANEL_COLUMNS, height * row_count))
    try:
        for axes, (_, row) in zip(panels.flat, chosen.iterrows()):
            _panel(axes, row, path[day], settings)
        for axes in panels.flat[len(chosen):]:
            axes.set_visible(False)
        figure.suptitle(f"True and fitted densities of the made-up market, trade date {day}", color=plots.TEXT_COLOR)
        figure.tight_layout()
        Path(file_path).parent.mkdir(parents=True, exist_ok=True)
        figure.savefig(file_path, dpi=plots.DPI)
    finally:
        plt.close(figure)
