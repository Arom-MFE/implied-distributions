"""Daily closes from the stored Yahoo series, their log returns, and the returns each fit and trade date may use."""
import numpy as np
import pandas as pd

from datapull import storage, trading_calendar

LISTED_DATES = 10


def load_closes(data_dir, symbol: str, name: str, first_close, history_end) -> pd.DataFrame:
    """asof_date and Close of the stored series from first_close to history_end, in date order."""
    return storage.load_series(data_dir, symbol, name, first_close, history_end, columns=["asof_date", "Close"])


def _listed(days: list) -> str:
    """The first few dates of a list, and how many more there are."""
    text = ", ".join(day.isoformat() for day in days[:LISTED_DATES])
    return text + (f" and {len(days) - LISTED_DATES} more" if len(days) > LISTED_DATES else "")


def _calendar_problems(dates: list, first_day, history_end) -> list:
    """Problems with the bar dates against the NYSE sessions from the later of first_day and the calendar's start on."""
    start = max(trading_calendar.CALENDAR_START, first_day)
    end = trading_calendar.parse_date(history_end)
    sessions = [session.date for session in trading_calendar.sessions_between(start, end)] if start <= end else []
    if not sessions:
        return [f"there is no NYSE session from {start} to HISTORY_END {end} to check the series against"]
    bars = [day for day in dates if day >= start]
    if not bars or bars[-1] < sessions[-1]:
        last = bars[-1].isoformat() if bars else "before the calendar start"
        return [f"the series ends on {last}, before the last session {sessions[-1]} up to HISTORY_END; "
                f"pull the series again with scripts/pull_data.py, or import it again with scripts/import_closes.py"]
    missing = sorted(set(sessions) - set(bars))
    extra = sorted(set(bars) - set(sessions))
    problems = []
    if missing:
        problems.append(f"{len(missing)} NYSE session(s) from {start} on have no bar: {_listed(missing)}")
    if extra:
        problems.append(f"{len(extra)} bar(s) from {start} on fall on no NYSE session: {_listed(extra)}")
    return problems


def series_problems(closes, first_close, history_end) -> list:
    """Problems with the closes: the first bar, the order, the values, and the calendar sessions from first_close on."""
    if closes.empty:
        return [f"the series holds no bar from FIRST_CLOSE {first_close} to HISTORY_END {history_end}"]
    first_day = trading_calendar.parse_date(first_close)
    dates = list(closes["asof_date"])
    problems = []
    if dates[0] != first_day:
        problems.append(f"FIRST_CLOSE {first_day} is not a bar of the series; the first bar from there is {dates[0]}")
    if any(later <= earlier for earlier, later in zip(dates, dates[1:])):
        problems.append("the bar dates are not strictly increasing")
    values = closes["Close"].to_numpy(dtype=float)
    bad = ~(np.isfinite(values) & (values > 0))
    if bad.any():
        problems.append(f"{int(bad.sum())} close(s) are not finite and positive: "
                        f"{_listed(list(closes['asof_date'][bad]))}")
    return problems + _calendar_problems(dates, first_day, history_end)


def log_returns(closes) -> pd.DataFrame:
    """asof_date, close and log_return = ln(C_s / C_(s-1)) on consecutive bars; the first bar only opens a return."""
    values = closes["Close"].to_numpy(dtype=float)
    return pd.DataFrame({
        "asof_date": closes["asof_date"].iloc[1:].to_numpy(),
        "close": values[1:],
        "log_return": np.log(values[1:] / values[:-1]),
    })


def day_numbers(returns) -> np.ndarray:
    """The return dates as datetime64 days, for searching."""
    return np.array(returns["asof_date"].tolist(), dtype="datetime64[D]")


def count_before(numbers, day) -> int:
    """Number of returns dated strictly before day."""
    return int(np.searchsorted(numbers, np.datetime64(trading_calendar.parse_date(day), "D"), side="left"))


def count_through(numbers, day) -> int:
    """Number of returns dated on or before day."""
    return int(np.searchsorted(numbers, np.datetime64(trading_calendar.parse_date(day), "D"), side="right"))


def fit_window(numbers, fit_date, window_sessions) -> tuple:
    """(first, stop) positions of a fit's returns: every one dated before fit_date, or only the latest window_sessions."""
    stop = count_before(numbers, fit_date)
    first = 0 if window_sessions is None else stop - window_sessions
    if first < 0:
        raise ValueError(f"fit date {fit_date}: {stop} return(s) before it, fewer than WINDOW_SESSIONS {window_sessions}")
    if stop == first:
        raise ValueError(f"fit date {fit_date}: no return before it")
    return first, stop
