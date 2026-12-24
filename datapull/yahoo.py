"""One daily series from Yahoo Finance: fetch the whole range, check it against the NYSE calendar,
and add the new bars to the stored file."""
import datetime
from pathlib import Path

import pandas as pd

from datapull import storage, trading_calendar
from datapull.trading_calendar import Session

FRONT_COLUMNS = ["symbol", "ticker", "asof_date"]
PRICE_COLUMNS = ("Open", "High", "Low", "Close")
LISTED = 10


class RequestError(Exception):
    """A Yahoo request failed or came back empty; it is recorded and the run goes on."""


def _listed(items: list) -> str:
    """The first few items as text, with how many more there are."""
    text = ", ".join(str(item) for item in items[:LISTED])
    return text + (f" and {len(items) - LISTED} more" if len(items) > LISTED else "")


def fetch(ticker: str, args: dict, end_date: datetime.date) -> pd.DataFrame:
    """Bars of ticker from args start to end_date, end exclusive, as Ticker.history returns them."""
    # imported here, so yfinance loads only when a Yahoo series is pulled
    import yfinance as yf

    # the library only logs errors unless this is off
    yf.config.debug.hide_exceptions = False
    described = f"yfinance Ticker({ticker!r}).history(start={args['start']!r}, end={end_date.isoformat()!r})"
    try:
        raw = yf.Ticker(ticker).history(
            start=args["start"], end=end_date.isoformat(), interval=args["interval"],
            auto_adjust=args["auto_adjust"], actions=args["actions"], repair=False, keepna=False,
        )
    except Exception as error:
        raise RequestError(f"{described} failed: {type(error).__name__}: {error}") from error
    if not isinstance(raw, pd.DataFrame):
        raise RequestError(f"{described} returned {type(raw).__name__}, expected a pandas DataFrame")
    if raw.empty:
        raise RequestError(f"{described} returned no bars")
    return raw


def to_frame(raw: pd.DataFrame, symbol: str, ticker: str) -> pd.DataFrame:
    """symbol, ticker and asof_date in front of the vendor columns; the index, midnight Eastern, gives asof_date."""
    index = raw.index
    if not isinstance(index, pd.DatetimeIndex) or index.tz is None:
        raise ValueError(f"{ticker}: expected a timezone-aware DatetimeIndex, got {type(index).__name__}")
    taken = [name for name in FRONT_COLUMNS if name in raw.columns]
    if taken:
        raise ValueError(f"{ticker}: vendor columns {taken} clash with our columns")
    local = index.tz_convert(trading_calendar.EASTERN)
    off_midnight = local[local != local.normalize()]
    if len(off_midnight):
        listed = _listed(list(off_midnight))
        raise ValueError(f"{ticker}: {len(off_midnight)} bars are not stamped at midnight ET: {listed}")
    front = pd.DataFrame({"symbol": symbol, "ticker": ticker, "asof_date": local.date}, index=index)
    return pd.concat([front, raw], axis=1).reset_index(drop=True)


def check_bars(frame: pd.DataFrame, expected_dates: list) -> None:
    """Raise naming the dates unless there is one bar per expected session, none on another day, and full prices."""
    problems = []
    dates = frame["asof_date"]
    repeated = sorted(set(dates[dates.duplicated()]))
    if repeated:
        problems.append(f"{len(repeated)} dates have more than one bar: {_listed(repeated)}")
    missing = sorted(set(expected_dates) - set(dates))
    if missing:
        problems.append(f"{len(missing)} sessions have no bar: {_listed(missing)}")
    extra = sorted(set(dates) - set(expected_dates))
    if extra:
        problems.append(f"{len(extra)} bars fall on a day that is not an expected session: {_listed(extra)}")
    for column in PRICE_COLUMNS:
        if column not in frame.columns:
            problems.append(f"column {column} is missing; columns are {list(frame.columns)}")
            continue
        empty = sorted(dates[frame[column].isna()])
        if empty:
            problems.append(f"{column} is missing on {len(empty)} bars: {_listed(empty)}")
    if problems:
        raise ValueError(f"{frame['ticker'].iloc[0]} bars fail the checks:\n  " + "\n  ".join(problems))


def _differences(stored: pd.DataFrame, fetched: pd.DataFrame) -> list[str]:
    """Each column with the dates where the stored and fetched rows differ; both are indexed by asof_date alike."""
    found = []
    for column in stored.columns:
        before, after = stored[column], fetched[column]
        # a value missing on both sides counts as the same
        differs = ~((before == after) | (before.isna() & after.isna()))
        if differs.any():
            found.append(f"{column} on {_listed(sorted(stored.index[differs.to_numpy()]))}")
    return found


def merge(stored: pd.DataFrame, fetched: pd.DataFrame) -> tuple[pd.DataFrame, int, int]:
    """Stored rows followed by the fetched bars after them, with how many were kept and added;
    raise if any stored row did not come back identical."""
    if list(stored.columns) != list(fetched.columns):
        raise ValueError(f"stored columns {list(stored.columns)} differ from fetched columns {list(fetched.columns)}")
    dtypes = [f"{column} {stored[column].dtype} vs {fetched[column].dtype}"
              for column in stored.columns if stored[column].dtype != fetched[column].dtype]
    if dtypes:
        raise ValueError(f"stored and fetched column types differ: {', '.join(dtypes)}")
    last = stored["asof_date"].max()
    old = fetched[fetched["asof_date"] <= last].set_index("asof_date", drop=False)
    kept = stored.set_index("asof_date", drop=False)
    problems = []
    lost = sorted(set(kept.index) - set(old.index))
    if lost:
        problems.append(f"{len(lost)} stored dates did not come back: {_listed(lost)}")
    unstored = sorted(set(old.index) - set(kept.index))
    if unstored:
        problems.append(f"{len(unstored)} fetched dates inside the stored range are not stored: {_listed(unstored)}")
    if not problems:
        problems += [f"values differ in {found}" for found in _differences(kept, old.loc[kept.index])]
    if problems:
        raise ValueError("the stored series did not come back identical, so it is left as it is:\n  "
                         + "\n  ".join(problems))
    new = fetched[fetched["asof_date"] > last]
    return pd.concat([stored, new], ignore_index=True), len(stored), len(new)


def update_series(entry: dict, symbol: str, data_dir, latest: Session, overwrite: bool) -> dict:
    """Fetch, check, merge and write one symbol of a yahoo_history entry; returns the manifest fields it sets."""
    args, name = entry["args"], entry["name"]
    ticker = args["tickers"][symbol]
    fetched = to_frame(fetch(ticker, args, latest.date), symbol, ticker)
    # end is exclusive, so the newest bar must be the session before the latest completed one
    check_bars(fetched, trading_calendar.session_dates(args["start"], latest.date)[:-1])
    stored = None if overwrite else storage.read_series(data_dir, symbol, name)
    if stored is None:
        series, kept, added = fetched, 0, len(fetched)
    else:
        series, kept, added = merge(stored, fetched)
    file = storage.series_path(data_dir, symbol, name)
    if stored is None or added:
        file = storage.write_series(data_dir, series, symbol, name)
    message = ("overwrite: " if overwrite else "") + f"kept {kept}, added {added}"
    return {"status": "ok", "date": series["asof_date"].iloc[-1].isoformat(), "rows": added,
            "file": file.relative_to(Path(data_dir)).as_posix(), "message": message}
