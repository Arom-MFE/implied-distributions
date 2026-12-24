"""Read the user's own CSV and Parquet files: named columns, dates and numbers, and the wording of bad rows."""
import re

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from pandas.api.types import is_datetime64_any_dtype, is_numeric_dtype

from datapull import trading_calendar

CSV_SUFFIX = ".csv"
SUFFIXES = (CSV_SUFFIX, ".parquet")
LISTED = 5
# a number as text: digits with an optional sign, point and exponent; float alone would also take 1_000
NUMBER_PATTERN = re.compile(r"\s*[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\s*", re.ASCII)


def is_readable(path) -> bool:
    """True for an existing .csv or .parquet file."""
    return path.is_file() and path.suffix in SUFFIXES


def _is_name(value) -> bool:
    """True for a column name: text that is not empty."""
    return isinstance(value, str) and bool(value)


def columns_problems(columns, required: tuple, optional: tuple) -> list:
    """Problems with COLUMNS: keys that are missing or unknown, and names that are not text; optional ones may be None."""
    if not isinstance(columns, dict) or set(columns) != {*required, *optional}:
        return [f"COLUMNS must be a dict with exactly the keys {[*required, *optional]}, got {columns!r}"]
    problems = [f"COLUMNS {key!r} must be a column name of the file, got {columns[key]!r}"
                for key in required if not _is_name(columns[key])]
    problems += [f"COLUMNS {key!r} must be a column name of the file or None, got {columns[key]!r}"
                 for key in optional if columns[key] is not None and not _is_name(columns[key])]
    return problems


def missing_columns(file, names: list) -> list:
    """A problem when the file lacks any of names, with the columns it has; empty otherwise."""
    if file.suffix == CSV_SUFFIX:
        present = list(pd.read_csv(file, nrows=0, index_col=False).columns)
    else:
        present = pq.read_schema(file).names
    missing = [name for name in names if name not in present]
    return [f"{file.name} has no column {missing}; its columns are {present}"] if missing else []


def read_columns(file, names: list) -> pd.DataFrame:
    """The named columns, which must exist, with rows numbered from 0; every column of a CSV as text."""
    if file.suffix == CSV_SUFFIX:
        # only an empty cell is missing; index_col=False: a comma ending every line would shift the columns by one
        return pd.read_csv(file, dtype=str, keep_default_na=False, na_values=[""], index_col=False,
                           usecols=lambda name: name in names)
    with pq.ParquetFile(file) as parquet:
        # without the pandas metadata a column that was saved as the index is still a column
        return parquet.read(columns=names).to_pandas(ignore_metadata=True)


def _date_or_none(value):
    """The date parse_date reads from value, or None when it refuses it."""
    try:
        return trading_calendar.parse_date(value)
    except ValueError:
        return None


def read_dates(column) -> pd.Series:
    """Each value as a datetime.date, missing where it cannot be read; a timestamp counts at midnight with no zone."""
    if is_datetime64_any_dtype(column):
        if column.dt.tz is not None:
            return pd.Series(None, index=column.index, dtype="object")
        return column.dt.date.astype("object").where(column == column.dt.normalize())
    # each value is parsed once: a file has few dates and many rows
    by_value = {value: _date_or_none(value) for value in column.dropna().unique()}
    return column.astype("object").map(by_value).astype("object")


def date_problems(column, dates, label: str) -> list:
    """A problem when dates, as read_dates returned them for column, are missing on any row, saying why."""
    if not is_datetime64_any_dtype(column):
        reason = "is not a date or text YYYY-MM-DD or YYYYMMDD"
    elif column.dt.tz is not None:
        reason = f"is a timestamp with a zone ({column.dt.tz}), so its day is not certain; give a date"
    else:
        reason = "is empty or a timestamp with a time of day; give a date or a timestamp at midnight"
    return bad_rows(column[dates.isna()], f"{label} that {reason}")


def _number_or_nan(value) -> float:
    """value as the nearest float64, missing when it is not a number."""
    if isinstance(value, str) and not NUMBER_PATTERN.fullmatch(value):
        return np.nan
    try:
        return float(value)
    except (TypeError, ValueError):
        return np.nan


def read_numbers(column) -> pd.Series:
    """Each value as float64, missing where it is empty or not a finite number."""
    if not is_numeric_dtype(column):
        # float rounds a text the same way on every pandas version; each value is read once
        by_value = {value: _number_or_nan(value) for value in column.dropna().unique()}
        column = column.astype("object").map(by_value)
    numbers = column.astype("float64")
    return numbers.where(np.isfinite(numbers))


def _shown(value) -> str:
    """A value in a message: text in quotes, so that a stray space shows, and a missing one as empty."""
    if isinstance(value, str):
        return repr(value)
    return "empty" if pd.isna(value) else str(value)


def listed(items: list, count: int) -> str:
    """The first few items as text, and how many more there are of count."""
    return ", ".join(str(item) for item in items[:LISTED]) + (f" and {count - LISTED} more" if count > LISTED else "")


def bad_rows(values, what: str) -> list:
    """One problem line for the values of the bad rows: how many, and the first few with their row; empty if none."""
    if values.empty:
        return []
    # rows are counted from 1 below the header
    first = [f"{_shown(value)} in row {position + 1}" for position, value in values.head(LISTED).items()]
    return [f"{len(values)} row(s) with {what}: {listed(first, len(values))}"]
