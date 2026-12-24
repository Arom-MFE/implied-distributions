"""The made-up market: its true prices and densities, one path of the index, and its quotes and closes as source files.

There are no rates and no dividends, so the forward is the close and the discount factor is 1.
"""
import itertools
import math
import numbers
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from scipy.special import ndtr

from datapull import trading_calendar
from rnd import black

SETTINGS_KEYS = (
    "start", "end", "seed", "first_close", "expiry_distances", "calm_share", "calm_vol", "rough_vol", "rough_mean",
    "strike_step", "strike_range", "tick", "half_spread", "mid_noise",
)
# strikes and quotes are rounded to this many decimals, so that 3 ticks of 0.05 are 0.15
STEP_DECIMALS = 10

# the source files, with column names and labels of their own as any outside file has them
QUOTES_FOLDER = "quotes"
CLOSES_FILE = "closes.csv"
PART_SUFFIX = ".part"
QUOTE_COLUMNS = {"date": "quote_date", "expiration": "expiration", "strike": "strike", "right": "right", "bid": "bid",
                 "ask": "ask", "timestamp": None, "root": None}
CLOSE_COLUMNS = {"date": "date", "close": "close"}
CALL_LABEL = "C"
PUT_LABEL = "P"


def _is_number(value) -> bool:
    """True for a finite real number; bools are refused."""
    return isinstance(value, numbers.Real) and not isinstance(value, bool) and math.isfinite(value)


def _is_int_at_least(value, minimum: int) -> bool:
    """True for an int of at least minimum; bools are refused."""
    return isinstance(value, numbers.Integral) and not isinstance(value, bool) and value >= minimum


def _is_date_text(value) -> bool:
    """True for a real calendar date written as YYYY-MM-DD."""
    try:
        return isinstance(value, str) and trading_calendar.parse_date(value).isoformat() == value
    except ValueError:
        return False


def _is_distances(value) -> bool:
    """True for a non-empty list of different ints of at least 1."""
    return (isinstance(value, list) and bool(value) and all(_is_int_at_least(item, 1) for item in value)
            and len(set(value)) == len(value))


def _is_strike_range(value) -> bool:
    """True for a pair of numbers around 1."""
    return (isinstance(value, (tuple, list)) and len(value) == 2 and all(_is_number(item) for item in value)
            and 0 < value[0] < 1 < value[1])


def _value_problems(settings: dict) -> list:
    """Problems with the settings that can be judged one by one."""
    above_zero = (lambda value: _is_number(value) and value > 0, "a number above 0")
    rules = {
        "start": (_is_date_text, "a date as 'YYYY-MM-DD'"),
        "end": (_is_date_text, "a date as 'YYYY-MM-DD'"),
        "seed": (lambda value: _is_int_at_least(value, 0), "a whole number of at least 0"),
        "expiry_distances": (_is_distances, "a non-empty list of different whole numbers of at least 1"),
        "calm_share": (lambda value: _is_number(value) and 0 < value < 1, "a number strictly between 0 and 1"),
        "rough_mean": (_is_number, "a finite number"),
        "strike_range": (_is_strike_range, "a pair of numbers above 0, the first below 1 and the second above 1"),
        # above 1 the noise could push the true price outside bid and ask
        "mid_noise": (lambda value: _is_number(value) and 0 <= value <= 1, "a number from 0 to 1"),
        **{key: above_zero for key in ("first_close", "calm_vol", "rough_vol", "strike_step", "tick", "half_spread")},
    }
    return [f"{key.upper()} must be {wanted}, got {settings[key]!r}" for key, (passes, wanted) in rules.items()
            if not passes(settings[key])]


def _joint_problems(settings: dict) -> list:
    """Problems with settings that are valid one by one: no calm mean, or sessions outside the loaded calendar."""
    problems = []
    if _rough_gross_return(settings) >= 1:
        problems.append("the rough days alone bring the expected gross return of a session to 1 or more, so no calm "
                        "mean can make it 1; raise CALM_SHARE, or lower ROUGH_MEAN or ROUGH_VOL")
    try:
        session_dates(settings)
    except ValueError as error:
        problems.append(f"START and END: {error}")
    return problems


def validate_settings(settings) -> None:
    """Raise one ValueError listing every problem with the market settings."""
    if not isinstance(settings, dict) or set(settings) != set(SETTINGS_KEYS):
        raise ValueError(f"market settings must be a dict with exactly the keys {list(SETTINGS_KEYS)}, got {settings!r}")
    # how the settings fit together can only be judged once each of them is valid
    problems = _value_problems(settings) or _joint_problems(settings)
    if problems:
        raise ValueError("market settings have problems:\n  " + "\n  ".join(problems))


def session_dates(settings: dict) -> list:
    """NYSE sessions from the one before the first trade date to the last expiry."""
    start, end = (trading_calendar.parse_date(settings[key]) for key in ("start", "end"))
    days = trading_calendar.session_dates(trading_calendar.CALENDAR_START, trading_calendar.CALENDAR_END)
    trade_positions = [position for position, day in enumerate(days) if start <= day <= end]
    if not trade_positions:
        raise ValueError(f"no NYSE session from {start} to {end} in the loaded calendar")
    first, last = trade_positions[0] - 1, trade_positions[-1] + max(settings["expiry_distances"])
    if first < 0 or last >= len(days):
        raise ValueError(f"the session before {start} or the last expiry after {end} is outside the loaded calendar, "
                         f"{days[0]} to {days[-1]}")
    return days[first:last + 1]


def _rough_gross_return(settings: dict) -> float:
    """What the rough days add to the expected gross return of a session."""
    return (1 - settings["calm_share"]) * math.exp(settings["rough_mean"] + settings["rough_vol"] ** 2 / 2)


def calm_mean(settings: dict) -> float:
    """Mean log return of a calm day that makes the expected gross return of a session exactly 1."""
    calm_gross_return = (1 - _rough_gross_return(settings)) / settings["calm_share"]
    return math.log(calm_gross_return) - settings["calm_vol"] ** 2 / 2


def _normals(distance: int, settings: dict) -> tuple:
    """Weight, mean and variance of the normals the log return is a mixture of: one per number of rough days."""
    rough_days = np.arange(distance + 1)
    calm_days = distance - rough_days
    weight = stats.binom.pmf(rough_days, distance, 1 - settings["calm_share"])
    mean = calm_days * calm_mean(settings) + rough_days * settings["rough_mean"]
    variance = calm_days * settings["calm_vol"] ** 2 + rough_days * settings["rough_vol"] ** 2
    return weight, mean, variance


def true_price(strike, close: float, distance: int, is_call: bool, settings: dict) -> np.ndarray:
    """True price at each strike of an array, in index points, distance sessions before expiry."""
    weight, mean, variance = _normals(distance, settings)
    # each normal alone is a Black market with a forward of its own
    forward = close * np.exp(mean + variance / 2)
    k = np.log(np.asarray(strike, dtype=float)[:, None] / forward)
    return (weight * forward * black.normalized_price(k, variance, is_call)).sum(axis=1)


def true_distribution(strike, close: float, distance: int, settings: dict) -> np.ndarray:
    """True probability of ending at or below each strike of an array."""
    weight, mean, variance = _normals(distance, settings)
    log_return = np.log(np.asarray(strike, dtype=float) / close)[:, None]
    return (weight * ndtr((log_return - mean) / np.sqrt(variance))).sum(axis=1)


def true_density(strike, close: float, distance: int, settings: dict) -> np.ndarray:
    """True density per index point at each strike of an array."""
    weight, mean, variance = _normals(distance, settings)
    strike = np.asarray(strike, dtype=float)
    log_return = np.log(strike / close)[:, None]
    normal = np.exp(-((log_return - mean) ** 2) / (2 * variance)) / np.sqrt(2 * np.pi * variance)
    return (weight * normal).sum(axis=1) / strike


def draw_log_returns(count: int, settings: dict) -> tuple:
    """(is_rough, log return) of count sessions; a longer draw starts with the shorter one."""
    # one row per session: the first normal says calm or rough, the second is the return
    normals = np.random.default_rng(settings["seed"]).standard_normal((count, 2))
    is_rough = ndtr(normals[:, 0]) >= settings["calm_share"]
    mean = np.where(is_rough, settings["rough_mean"], calm_mean(settings))
    vol = np.where(is_rough, settings["rough_vol"], settings["calm_vol"])
    return is_rough, mean + vol * normals[:, 1]


def closes(settings: dict) -> pd.Series:
    """The index path by session date, from first_close on the session before start to the last expiry."""
    days = session_dates(settings)
    _, log_returns = draw_log_returns(len(days) - 1, settings)
    path = settings["first_close"] * np.exp(np.concatenate([[0.0], np.cumsum(log_returns)]))
    return pd.Series(path, index=pd.Index(days, dtype="object", name="date"), name="close")


def _whole_steps(count, size: float) -> np.ndarray:
    """count times size, rounded so that no float dust is left."""
    return np.round(count * size, STEP_DECIMALS)


def strikes(close: float, settings: dict) -> np.ndarray:
    """The listed strikes: every multiple of strike_step inside strike_range times the close."""
    low, high = (share * close / settings["strike_step"] for share in settings["strike_range"])
    return _whole_steps(np.arange(math.ceil(low), math.floor(high) + 1), settings["strike_step"])


def _bid_and_ask(price, noise: np.random.Generator, settings: dict) -> tuple:
    """Bids and asks around true prices: a noisy mid, then rounded outwards to whole ticks."""
    tick = settings["tick"]
    half_spread = np.maximum(tick, settings["half_spread"] * price)
    mid = price + noise.uniform(-1, 1, price.size) * settings["mid_noise"] * half_spread
    bid_ticks = np.maximum(np.floor((mid - half_spread) / tick), 0)
    ask_ticks = np.ceil((mid + half_spread) / tick)
    return _whole_steps(bid_ticks, tick), _whole_steps(ask_ticks, tick)


def session_quotes(day, expirations: dict, close: float, settings: dict) -> pd.DataFrame:
    """One trade date's quotes, a call and a put at every strike; expirations gives the expiry of each distance."""
    # the noise depends on the seed and the date alone, whichever other sessions are built
    noise = np.random.default_rng([settings["seed"], day.toordinal()])
    strike = strikes(close, settings)
    frames = []
    for distance, expiration in expirations.items():
        for label in (CALL_LABEL, PUT_LABEL):
            price = true_price(strike, close, distance, label == CALL_LABEL, settings)
            bid, ask = _bid_and_ask(price, noise, settings)
            frames.append(pd.DataFrame({"quote_date": day.isoformat(), "expiration": expiration.isoformat(),
                                        "strike": strike, "right": label, "bid": bid, "ask": ask}))
    return pd.concat(frames, ignore_index=True)


def _month_quotes(days: list, path: pd.Series, settings: dict) -> pd.DataFrame:
    """The quotes of several trade dates, one after the other."""
    sessions = list(path.index)
    frames = []
    for day in days:
        position = sessions.index(day)
        expirations = {distance: sessions[position + distance] for distance in settings["expiry_distances"]}
        frames.append(session_quotes(day, expirations, path[day], settings))
    return pd.concat(frames, ignore_index=True)


def _part_path(file: Path) -> Path:
    """The temporary name a source file is written under, so that a file that exists is complete."""
    return file.with_name(file.name + PART_SUFFIX)


def write_source(folder: Path, path: pd.Series, settings: dict) -> None:
    """Write the closes as one CSV and the quotes as one Parquet file per calendar month; stored files are kept."""
    (folder / QUOTES_FOLDER).mkdir(parents=True, exist_ok=True)
    written, kept = 0, 0
    closes_file = folder / CLOSES_FILE
    if not closes_file.exists():
        path.reset_index().to_csv(_part_path(closes_file), index=False)
        _part_path(closes_file).replace(closes_file)
    trade_dates = list(path.index)[1:len(path) - max(settings["expiry_distances"])]
    for month, days in itertools.groupby(trade_dates, key=lambda day: f"{day:%Y-%m}"):
        file = folder / QUOTES_FOLDER / f"{month}.parquet"
        if file.exists():
            kept += 1
            continue
        _month_quotes(list(days), path, settings).to_parquet(_part_path(file), index=False)
        _part_path(file).replace(file)
        written += 1
    print(f"source files in {folder}: {len(path)} closes; {len(trade_dates)} trade dates of quotes, "
          f"{written} monthly file(s) written, {kept} kept")
