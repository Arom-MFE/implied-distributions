"""One daily close series from the user's own file, checked against the NYSE calendar and stored as one series."""
import datetime
import re
import time
from pathlib import Path

import pandas as pd

from datapull import storage, trading_calendar
from datapull.roots import UNDERLYING
from ingest import files

METHOD = "ingest.close_series.run"
NAME_PATTERN = r"[a-z0-9_]+"
COLUMN_KEYS = ("date", "close")


def _check_settings(source: Path, symbol, series_name, columns, overwrite) -> None:
    """Raise one ValueError listing every problem with the settings."""
    problems = []
    if not files.is_readable(source):
        problems.append(f"SOURCE {source} is not an existing file ending in {' or '.join(files.SUFFIXES)}")
    indexes = sorted(set(UNDERLYING.values()))
    if symbol not in indexes:
        problems.append(f"SYMBOL must be an index of the root table in datapull/roots.py, {indexes}, got {symbol!r}")
    if not isinstance(series_name, str) or not re.fullmatch(NAME_PATTERN, series_name):
        problems.append(f"SERIES_NAME must be lowercase letters, digits and underscores, got {series_name!r}")
    problems += files.columns_problems(columns, required=COLUMN_KEYS, optional=())
    if not isinstance(overwrite, bool):
        problems.append(f"OVERWRITE must be True or False, got {overwrite!r}")
    if problems:
        raise ValueError("import settings have problems:\n  " + "\n  ".join(problems))


def _calendar_problems(dates) -> list:
    """Bars on days that are not NYSE sessions, and sessions between the first and the last bar with no bar."""
    sessions = trading_calendar.session_dates(dates.min(), dates.max())
    problems = files.bad_rows(dates[~dates.isin(sessions)], "a bar on a day that is not an NYSE session")
    missing = sorted(set(sessions) - set(dates))
    if missing:
        problems.append(f"{len(missing)} session(s) between the first and the last bar with no bar: "
                        f"{files.listed(missing, len(missing))}")
    return problems


def _load_bars(file: Path, columns: dict) -> pd.DataFrame:
    """The file's bars as asof_date and Close in date order; raise one ValueError listing every problem."""
    problems = files.missing_columns(file, list(columns.values()))
    if problems:
        raise ValueError(problems[0])
    table = files.read_columns(file, list(columns.values()))
    if table.empty:
        raise ValueError(f"{file.name} holds no bar")
    dates = files.read_dates(table[columns["date"]])
    closes = files.read_numbers(table[columns["close"]])
    problems = files.date_problems(table[columns["date"]], dates, "a date")
    problems += files.bad_rows(dates[dates.notna() & dates.duplicated(keep=False)], "a date that has more than one bar")
    problems += files.bad_rows(table.loc[~(closes > 0), columns["close"]], "a close that is not a finite number above 0")
    # a date that cannot be read would also show up as a session with no bar
    if dates.notna().all():
        problems += _calendar_problems(dates)
    if problems:
        raise ValueError(f"{file.name} has problems, so nothing is stored:\n  " + "\n  ".join(problems))
    return pd.DataFrame({"asof_date": dates, "Close": closes}).sort_values("asof_date", ignore_index=True)


def _manifest_row(symbol: str, series_name: str, last_date, bar_count: int, file: str, seconds: float) -> dict:
    """The manifest row of a stored series, dated at its last bar."""
    return {
        "asset": storage.SERIES_ASSET, "symbol": symbol, "name": series_name, "date": last_date,
        "mode": storage.IMPORT_MODE, "status": "ok", "rows": bar_count, "expiries": "", "file": file,
        "pulled_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "seconds": round(seconds, 2), "message": "",
    }


def run(data_dir, source, symbol: str, series_name: str, columns: dict, overwrite: bool) -> int:
    """Check one file of daily closes and store it as the series symbol/series_name; returns the number of bars."""
    started = time.perf_counter()
    source = Path(source)
    _check_settings(source, symbol, series_name, columns, overwrite)
    stored = storage.series_path(data_dir, symbol, series_name)
    if stored.exists() and not overwrite:
        raise FileExistsError(f"{stored} already exists; set OVERWRITE to True to replace it")
    bars = _load_bars(source, columns)
    bars.insert(0, "symbol", symbol)
    storage.ensure_spec(data_dir, storage.SERIES_ASSET, symbol, series_name, {"method": METHOD, "args": {}})
    file = storage.write_series(data_dir, bars, symbol, series_name).relative_to(Path(data_dir)).as_posix()
    first_date, last_date = bars["asof_date"].iloc[0], bars["asof_date"].iloc[-1]
    storage.append_manifest(
        data_dir, _manifest_row(symbol, series_name, last_date, len(bars), file, time.perf_counter() - started)
    )
    print(f"import {symbol} {series_name} from {source}: {len(bars)} bars, {first_date} to {last_date}, stored in {file}")
    return len(bars)
