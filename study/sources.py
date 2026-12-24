"""Read the stored rows a study needs for one block and sum row values by trade date."""
import numpy as np
import pandas as pd

from correction import store
from datapull import trading_calendar
from evaluation import measures
from evaluation import store as evaluation_store

DISTANCE = "sessions_to_expiry"
LOG_DENSITY = "log_density"
# dates named in an error message
LISTED_DATES = 10


def _check_same_keys(raw, table, name: str, raw_name: str) -> None:
    """Raise unless table holds the keys and distances of raw in the same order."""
    if len(table) != len(raw):
        raise ValueError(f"{name} holds {len(table)} rows and {raw_name} {len(raw)}; they must hold the same keys")
    for column in [*measures.COMPARISON_KEYS, DISTANCE]:
        differ = table[column].to_numpy() != raw[column].to_numpy()
        if differ.any():
            raise ValueError(f"{name} and {raw_name} differ in {column} on {int(differ.sum())} rows")


def block_rows(output_dir, evaluation_name: str, source_run: str, roots: list, names: list, block,
               sample: str) -> dict:
    """The block's rows of the raw source and of each name, keyed by folder name for raw and by name otherwise."""
    columns = [*measures.COMPARISON_KEYS, DISTANCE, measures.SAMPLES[sample], LOG_DENSITY]
    start, end = block
    raw_name = store.raw_source_name(source_run)
    raw = evaluation_store.load_rows(output_dir, evaluation_name, raw_name, roots, start, end, columns)
    if raw.empty:
        raise ValueError(f"{raw_name} holds no rows from {start} to {end}")
    tables = {raw_name: raw}
    for name in names:
        table = store.load_rows(output_dir, evaluation_name, source_run, name, roots, start, end, columns)
        _check_same_keys(raw, table, name, raw_name)
        tables[name] = table
    return tables


def trade_dates(block) -> list:
    """The NYSE session dates of the block, both ends included."""
    return trading_calendar.session_dates(*block)


def per_date(values, asof_dates, dates) -> np.ndarray:
    """Sum of each column of values (rows x columns) on every date of dates, 0 on a date without a row."""
    values = np.asarray(values, dtype=float)
    if values.ndim != 2 or values.shape[0] != len(asof_dates):
        raise ValueError(f"values must be rows x columns with {len(asof_dates)} rows, got shape {values.shape}")
    positions = pd.Index(dates).get_indexer(asof_dates)
    unknown = positions < 0
    if unknown.any():
        listed = ", ".join(str(day) for day in pd.unique(np.asarray(asof_dates)[unknown])[:LISTED_DATES])
        raise ValueError(f"{int(unknown.sum())} rows fall on dates outside the trade dates, such as {listed}")
    return np.column_stack([np.bincount(positions, weights=column, minlength=len(dates)) for column in values.T])
