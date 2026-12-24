"""Named closes sets: one index close per session from listed sources in priority order, under <output_dir>/closes."""
import collections
import re
from pathlib import Path

import numpy as np
import pandas as pd

from datapull import storage, trading_calendar
from datapull.roots import UNDERLYING

CLOSES_FOLDER = "closes"
ASSET = "index"
METHOD = "evaluation.closes.add_missing"
NAME_PATTERN = r"[a-z0-9_]+"
DATE_PATTERN = r"\d{4}-\d{2}-\d{2}"
CLOSE_COLUMNS = ["symbol", "asof_date", "close", "close_timestamp", "source"]
READ_COLUMNS = ["asof_date", "close", "close_timestamp"]

# the source assets, and for each its dataset, price column and time column; a Yahoo bar carries no time
OPTIONS = "options"
INDEX = "index"
YAHOO = storage.SERIES_ASSET
SOURCE_COLUMNS = {
    OPTIONS: ("greeks_eod", "underlying_price_th", "underlying_timestamp_th"),
    INDEX: ("eod", "close", "last_trade"),
    YAHOO: ("daily", "Close", None),
}
# index points by which an option file's close and the index file's close may differ
CLOSE_TOLERANCE = 0.01
# the unit of the stored ThetaData close times, so a missing Yahoo time reads back with the same type
TIMESTAMP_TYPE = pd.DatetimeTZDtype(unit="us", tz=trading_calendar.EASTERN)


def folder(output_dir) -> Path:
    """<output_dir>/closes, the storage data_dir of the closes."""
    return Path(output_dir) / CLOSES_FOLDER


def name_problems(closes_name) -> list:
    """A problem when the set name is not lowercase letters, digits and underscores; empty otherwise."""
    if isinstance(closes_name, str) and re.fullmatch(NAME_PATTERN, closes_name):
        return []
    return [f"closes_name must be lowercase letters, digits and underscores, got {closes_name!r}"]


def _is_source(source) -> bool:
    """True for a tuple or list of three texts."""
    return isinstance(source, (tuple, list)) and len(source) == 3 and all(isinstance(part, str) for part in source)


def _one_source_problems(source, index_symbol) -> list:
    """Problems with one (asset, symbol, dataset) source of index_symbol's closes."""
    if not _is_source(source):
        return [f"close source {source!r} must be (asset, symbol, dataset) as text"]
    asset, symbol, dataset = source
    if asset not in SOURCE_COLUMNS:
        return [f"close source {source!r}: asset must be one of {list(SOURCE_COLUMNS)}"]
    problems = []
    if dataset != SOURCE_COLUMNS[asset][0]:
        problems.append(f"close source {source!r}: a close from {asset} comes from {SOURCE_COLUMNS[asset][0]!r}")
    if asset == OPTIONS and UNDERLYING.get(symbol) != index_symbol:
        problems.append(f"close source {source!r}: {symbol!r} is not an option root on the index {index_symbol!r}")
    if asset != OPTIONS and symbol != index_symbol:
        problems.append(f"close source {source!r}: the symbol must be the index {index_symbol!r}")
    return problems


def source_problems(sources, index_symbol) -> list:
    """Problems with the close sources: not a non-empty list, a source that is not allowed, a repeated source."""
    if not isinstance(sources, list) or not sources:
        return [f"close sources must be a non-empty list of (asset, symbol, dataset), got {sources!r}"]
    problems = [problem for source in sources for problem in _one_source_problems(source, index_symbol)]
    counts = collections.Counter(tuple(source) for source in sources if _is_source(source))
    repeated = [source_text(source) for source, count in counts.items() if count > 1]
    return problems + ([f"close sources given more than once: {', '.join(repeated)}"] if repeated else [])


def excluded_problems(excluded) -> list:
    """Problems with the excluded closes: not a list, an entry that is not an NYSE session as YYYY-MM-DD, a repeat."""
    if not isinstance(excluded, list):
        return [f"excluded closes must be a list of 'YYYY-MM-DD' texts, got {excluded!r}"]
    problems = []
    for value in excluded:
        if not isinstance(value, str) or not re.fullmatch(DATE_PATTERN, value):
            problems.append(f"excluded close {value!r} is not 'YYYY-MM-DD' text")
            continue
        try:
            is_session = trading_calendar.session_on(value) is not None
        except ValueError as error:
            problems.append(f"excluded close {value!r}: {error}")
            continue
        if not is_session:
            problems.append(f"excluded close {value} is not an NYSE session")
    repeated = sorted(value for value, count in collections.Counter(map(repr, excluded)).items() if count > 1)
    return problems + ([f"excluded closes given more than once: {', '.join(repeated)}"] if repeated else [])


def source_text(source) -> str:
    """The source text of a close, e.g. options/SPXW/greeks_eod or yahoo/SPX/daily."""
    return "/".join(source)


def set_spec(sources: list, excluded_dates: list) -> dict:
    """What a closes set depends on, saved as its _spec.json: the sources in order, the tolerance, the excluded dates."""
    listed = [{"asset": asset, "symbol": symbol, "dataset": dataset, "price_column": SOURCE_COLUMNS[asset][1],
               "time_column": SOURCE_COLUMNS[asset][2]} for asset, symbol, dataset in sources]
    return {"method": METHOD, "args": {
        "sources": listed, "close_tolerance": CLOSE_TOLERANCE, "excluded_dates": sorted(excluded_dates),
    }}


def ensure_set(output_dir, index_symbol: str, closes_name: str, sources: list, excluded_dates: list) -> None:
    """Save the set's spec on first use; raise if it differs from the stored one."""
    storage.ensure_spec(folder(output_dir), ASSET, index_symbol, closes_name, set_spec(sources, excluded_dates))


def _by_year(days: list) -> list:
    """Days grouped by calendar year, each group in date order."""
    years = {}
    for day in days:
        years.setdefault(day.year, []).append(day)
    return list(years.values())


def _summary(data_dir, asset: str, symbol: str, dataset: str, price_column: str, time_column: str, days: list):
    """Rows, distinct prices and times, and the first price and time per stored session of days."""
    frame = storage.load(data_dir, asset, symbol, dataset, days[0], days[-1],
                         columns=["asof_date", price_column, time_column])
    grouped = frame.groupby("asof_date")
    return pd.DataFrame({
        "rows": grouped.size(),
        "prices": grouped[price_column].nunique(dropna=False),
        "times": grouped[time_column].nunique(dropna=False),
        "price": grouped[price_column].first(),
        "time": grouped[time_column].first(),
    })


def _check_price_and_time(label: str, price, time) -> None:
    """Raise unless price is finite and above 0 and time is a timezone-aware timestamp."""
    if not (np.isfinite(price) and price > 0):
        raise ValueError(f"{label}: close {price!r} is not a finite number above 0")
    if pd.isna(time) or time.tzinfo is None:
        raise ValueError(f"{label}: close time {time!r} is missing or has no time zone")


def _check_session(source, day, summary) -> None:
    """Raise unless a session's file holds rows and passes its source's check: one price and time, or one row."""
    label = f"{source_text(source)} {day}"
    if day not in summary.index:
        raise ValueError(f"{label}: the file holds no rows")
    row = summary.loc[day]
    _, price_column, time_column = SOURCE_COLUMNS[source[0]]
    if source[0] == OPTIONS and (row["prices"] != 1 or row["times"] != 1):
        raise ValueError(f"{label}: {price_column} has {row['prices']} distinct values and {time_column} "
                         f"{row['times']}; expected one of each")
    if source[0] == INDEX and row["rows"] != 1:
        raise ValueError(f"{label}: the file holds {row['rows']} rows; expected one")
    _check_price_and_time(label, row["price"], row["time"])


def _thetadata_year(data_dir, source, days: list) -> pd.DataFrame:
    """The checked closes of one calendar year's days from a ThetaData source; sessions with no file are left out."""
    asset, symbol, dataset = source
    stored = [day for day in days if storage.has(data_dir, asset, symbol, dataset, day)]
    if not stored:
        return pd.DataFrame(columns=READ_COLUMNS)
    # greeks_eod is large, so only the three columns of this year's span are read
    summary = _summary(data_dir, asset, symbol, dataset, *SOURCE_COLUMNS[asset][1:], stored)
    for day in stored:
        _check_session(source, day, summary)
    chosen = summary.loc[stored]
    return pd.DataFrame({
        "asof_date": pd.Series(stored, dtype="object"),
        "close": chosen["price"].to_numpy(dtype=float),
        "close_timestamp": chosen["time"].reset_index(drop=True),
    })


def _yahoo_closes(data_dir, source, start, end, sessions: list) -> pd.DataFrame:
    """The checked closes of a Yahoo series from start to end: one bar per session, a finite Close above 0, no time."""
    _, symbol, dataset = source
    price_column = SOURCE_COLUMNS[YAHOO][1]
    bars = storage.load_series(data_dir, symbol, dataset, start, end, columns=["asof_date", price_column])
    label = source_text(source)
    repeated = bars["asof_date"].duplicated(keep=False)
    if repeated.any():
        raise ValueError(f"{label}: more than one bar on {sorted(set(bars.loc[repeated, 'asof_date']))}")
    off_session = ~bars["asof_date"].isin(sessions)
    if off_session.any():
        raise ValueError(f"{label}: bars on days that are not sessions: {list(bars.loc[off_session, 'asof_date'])}")
    close = bars[price_column].to_numpy(dtype=float)
    bad = ~(np.isfinite(close) & (close > 0))
    if bad.any():
        raise ValueError(f"{label}: {price_column} is not finite and above 0 on {list(bars.loc[bad, 'asof_date'])}")
    return pd.DataFrame({
        "asof_date": bars["asof_date"].astype("object"), "close": close,
        "close_timestamp": pd.Series(pd.NaT, index=bars.index, dtype=TIMESTAMP_TYPE),
    })


def read_closes(data_dir, source, start, end) -> pd.DataFrame:
    """Checked closes of one source from start to end as asof_date, close, close_timestamp, in date order."""
    sessions = [session.date for session in trading_calendar.sessions_between(start, end)]
    if source[0] == YAHOO:
        return _yahoo_closes(data_dir, source, start, end, sessions)
    # a calendar year at a time, so a large option file range is never held whole
    years = [_thetadata_year(data_dir, source, days) for days in _by_year(sessions)]
    years = [frame for frame in years if not frame.empty]
    if not years:
        return pd.DataFrame(columns=READ_COLUMNS)
    return pd.concat(years, ignore_index=True)


def _chosen(day, sources: list, found: dict):
    """(close, close_timestamp, source text) of the first listed source with a close on day, or None."""
    # every option close must agree with the index close; Yahoo is compared by the close check only
    have = [(source, found[source_text(source)][day]) for source in sources if day in found[source_text(source)]]
    index_closes = [(source, value) for source, value in have if source[0] == INDEX]
    for option_source, (option_close, _) in [(source, value) for source, value in have if source[0] == OPTIONS]:
        for index_source, (index_close, _) in index_closes:
            gap = abs(option_close - index_close)
            if not gap <= CLOSE_TOLERANCE:
                raise ValueError(
                    f"{day}: {source_text(option_source)} close {option_close} and {source_text(index_source)} close "
                    f"{index_close} differ by {gap}, more than {CLOSE_TOLERANCE} index points"
                )
    if not have:
        return None
    source, (close, close_timestamp) = have[0]
    return close, close_timestamp, source_text(source)


def _close_frame(index_symbol: str, day, close: float, close_timestamp, source: str) -> pd.DataFrame:
    """One session's close as the one-row frame that is stored."""
    if pd.isna(close_timestamp):
        timestamp = pd.Series([pd.NaT], dtype=TIMESTAMP_TYPE)
    else:
        timestamp = pd.Series([close_timestamp]).dt.tz_convert(trading_calendar.EASTERN)
    return pd.DataFrame({
        "symbol": pd.Series([index_symbol], dtype="str"),
        "asof_date": pd.Series([day], dtype="object"),
        "close": pd.Series([close], dtype="float64"),
        "close_timestamp": timestamp,
        "source": pd.Series([source], dtype="str"),
    })[CLOSE_COLUMNS]


def _listed(days: list) -> str:
    """Days as text after a colon, or nothing when there are none."""
    return ": " + ", ".join(day.isoformat() for day in days) if days else ""


def add_missing(data_dir, output_dir, index_symbol: str, closes_name: str, sources: list, excluded_dates: list,
                start, end) -> dict:
    """Store a close for every session from start to end that has none yet and is not excluded; returns the counts."""
    ensure_set(output_dir, index_symbol, closes_name, sources, excluded_dates)
    excluded = {trading_calendar.parse_date(day) for day in excluded_dates}
    sessions = [session.date for session in trading_calendar.sessions_between(start, end)]
    stored = {day for day in sessions if storage.has(folder(output_dir), ASSET, index_symbol, closes_name, day)}
    excluded_here = [day for day in sessions if day in excluded]
    to_add = [day for day in sessions if day not in stored and day not in excluded]
    counts = {"sessions": len(sessions), "already stored": len(stored),
              **{f"added from {source_text(source)}": 0 for source in sources}}
    without = []
    for days in _by_year(to_add):
        found = {}
        for source in sources:
            frame = read_closes(data_dir, source, days[0], days[-1])
            found[source_text(source)] = dict(zip(frame["asof_date"], zip(frame["close"], frame["close_timestamp"])))
        for day in days:
            chosen = _chosen(day, sources, found)
            if chosen is None:
                without.append(day)
                continue
            storage.write(folder(output_dir), _close_frame(index_symbol, day, *chosen), ASSET, index_symbol,
                          closes_name, day, overwrite=False)
            counts[f"added from {chosen[2]}"] += 1
    counts["excluded"] = len(excluded_here)
    counts["without a close"] = len(without)
    added = ", ".join(f"{label} {value}" for label, value in counts.items()
                      if label not in ("excluded", "without a close"))
    print(f"closes {index_symbol} {closes_name} {start} to {end}: {added}; excluded {len(excluded_here)}"
          f"{_listed(excluded_here)}; without a close {len(without)}{_listed(without)}")
    return counts


def load(output_dir, index_symbol: str, closes_name: str, start, end) -> pd.Series:
    """Stored closes of a set from start to end as a Series named close, indexed by asof_date (datetime.date)."""
    stored = storage.load(folder(output_dir), ASSET, index_symbol, closes_name, start, end,
                          columns=["asof_date", "close"])
    dates = pd.Index(stored["asof_date"], dtype="object", name="asof_date")
    if not dates.is_unique:
        raise ValueError(f"closes {closes_name} of {index_symbol} hold more than one row on "
                         f"{sorted(set(dates[dates.duplicated()]))}")
    return pd.Series(stored["close"].to_numpy(dtype=float), index=dates, name="close")


def counts_by_source(output_dir, index_symbol: str, closes_name: str, start, end) -> dict:
    """Stored closes of a set from start to end counted by source text, most common first."""
    stored = storage.load(folder(output_dir), ASSET, index_symbol, closes_name, start, end, columns=["source"])
    return {source: int(count) for source, count in stored["source"].value_counts().items()}
