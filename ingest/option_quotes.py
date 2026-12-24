"""Option quotes from the user's own files, checked and stored one file per session as the density step reads them."""
import collections
import datetime
import math
import numbers
import time
import zoneinfo
from pathlib import Path

import pandas as pd
from pandas.api.types import is_datetime64_any_dtype

from datapull import storage, trading_calendar
from datapull.roots import SETTLEMENT, UNDERLYING, enforce_window
from ingest import files
from rnd.quotes import CONTRACT_KEY, QUOTE_COLUMNS, RIGHTS

ASSET = "options"
NAME = "quote"
METHOD = "ingest.option_quotes.run"
REQUIRED_COLUMNS = ("date", "expiration", "strike", "right", "bid", "ask")
OPTIONAL_COLUMNS = ("timestamp", "root")
ASOF_FORMAT = "%H:%M"
# a quote time as text: a date, a time of day and, if it carries one, its offset from UTC
OFFSET_PATTERN = r"(?:Z|[+-]\d{2}:?\d{2})"
TIME_PATTERN = r"\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?" + OFFSET_PATTERN + "?"
OTHER_ROOTS = "other roots"
STORED = "skipped as stored"
SUMMARY_COUNTS = ("ok", "empty", STORED, "rows")


def _source_files(source: Path) -> tuple[list, list]:
    """The files to read in name order, and the names in a source folder that are not read."""
    entries = sorted(source.iterdir()) if source.is_dir() else [source]
    readable = [entry for entry in entries if files.is_readable(entry)]
    return readable, [entry.name for entry in entries if entry not in readable and not entry.name.startswith(".")]


def _time_of_day_problems(time_of_day) -> list:
    """A problem when time_of_day is not "close", "open" or "HH:MM"."""
    # whether a time of day can be read is the same for every session, so the calendar's first one will do
    first = trading_calendar.session_dates(trading_calendar.CALENDAR_START, trading_calendar.CALENDAR_END)[0]
    try:
        trading_calendar.resolve_time_of_day(trading_calendar.session_on(first), time_of_day)
    except ValueError as error:
        return [f"TIME_OF_DAY: {error}"]
    return []


def _check_settings(source: Path, root, time_of_day, max_dte, columns, call_label, put_label, strike_divisor,
                    timestamp_zone, overwrite) -> None:
    """Raise one ValueError listing every problem with the settings."""
    problems = []
    if not _source_files(source)[0]:
        problems.append(f"SOURCE {source} is not an existing file ending in {' or '.join(files.SUFFIXES)}, "
                        f"or a folder that holds one")
    known_roots = sorted(set(SETTLEMENT) & set(UNDERLYING))
    if root not in known_roots:
        problems.append(f"ROOT {root!r} is not in the root table of datapull/roots.py; known roots are {known_roots}")
    problems += _time_of_day_problems(time_of_day)
    # bool is a subclass of int, so True would otherwise pass as 1
    if isinstance(max_dte, bool) or not isinstance(max_dte, int) or max_dte < 1:
        problems.append(f"MAX_DTE must be a positive whole number of calendar days, got {max_dte!r}")
    problems += files.columns_problems(columns, REQUIRED_COLUMNS, OPTIONAL_COLUMNS)
    if call_label == put_label:
        problems.append(f"CALL_LABEL and PUT_LABEL must differ, both are {call_label!r}")
    is_number = isinstance(strike_divisor, numbers.Real) and not isinstance(strike_divisor, bool)
    if not is_number or not math.isfinite(strike_divisor) or strike_divisor <= 0:
        problems.append(f"STRIKE_DIVISOR must be a positive number, got {strike_divisor!r}")
    if timestamp_zone not in zoneinfo.available_timezones():
        problems.append(f"TIMESTAMP_ZONE must be a zone name such as 'America/New_York', got {timestamp_zone!r}")
    if not isinstance(overwrite, bool):
        problems.append(f"OVERWRITE must be True or False, got {overwrite!r}")
    if problems:
        raise ValueError("import settings have problems:\n  " + "\n  ".join(problems))


def _is_root(table, columns: dict, root: str) -> pd.Series:
    """True on the rows of root; every row when the file has no root column."""
    if columns["root"] is None:
        return pd.Series(True, index=table.index)
    return table[columns["root"]] == root


def _dates_per_file(source_files: list, columns: dict, root: str) -> dict:
    """Each file's dates with rows of root; raise on a missing column, on no such row, or on a date in two files."""
    named = [name for name in columns.values() if name is not None]
    problems = [problem for file in source_files for problem in files.missing_columns(file, named)]
    if problems:
        raise ValueError("the files lack columns that COLUMNS names:\n  " + "\n  ".join(problems))
    row_count, dates_per_file, files_per_date = 0, {}, collections.defaultdict(list)
    for file in source_files:
        table = files.read_columns(file, [columns[key] for key in ("date", "root") if columns[key] is not None])
        dates = files.read_dates(table.loc[_is_root(table, columns, root), columns["date"]])
        row_count += len(dates)
        dates_per_file[file] = sorted(set(dates.dropna()))
        for day in dates_per_file[file]:
            files_per_date[day].append(file.name)
    if not row_count:
        raise ValueError(f"no row of root {root!r} in {', '.join(file.name for file in source_files)}")
    # a stored file means a complete session, so half a session must never be written
    split = [f"{day} in {' and '.join(names)}" for day, names in sorted(files_per_date.items()) if len(names) > 1]
    if split:
        raise ValueError(f"{len(split)} session(s) have rows in more than one file, so nothing is stored: "
                         f"{files.listed(split, len(split))}")
    return dates_per_file


def _read_times(column, timestamp_zone: str) -> pd.Series:
    """Quote times in Eastern at microseconds, missing where unreadable; one with no zone is read in timestamp_zone."""
    if is_datetime64_any_dtype(column):
        zoned, local = (column, None) if column.dt.tz is not None else (None, column)
    else:
        text = column.astype("str")
        text = text.where(text.str.fullmatch(TIME_PATTERN, na=False))
        has_offset = text.str.contains(OFFSET_PATTERN + "$", na=False)
        zoned = pd.to_datetime(text.where(has_offset), format="ISO8601", utc=True, errors="coerce")
        local = pd.to_datetime(text.where(~has_offset), format="ISO8601", errors="coerce")
    if local is not None:
        # an hour the clock change skips or repeats has no certain time, so it counts as unreadable
        local = local.dt.tz_localize(timestamp_zone, ambiguous="NaT", nonexistent="NaT").dt.tz_convert("UTC")
        zoned = local if zoned is None else zoned.fillna(local)
    return zoned.dt.tz_convert(trading_calendar.EASTERN).dt.as_unit("us")


def _convert(table, columns: dict, labels: dict, strike_divisor, timestamp_zone: str) -> pd.DataFrame:
    """The file's rows under our names and types, in its row order; what cannot be read is missing."""
    strike = files.read_numbers(table[columns["strike"]]) / strike_divisor
    expiration = files.read_dates(table[columns["expiration"]])
    # object keeps a missing value missing, and a column with nothing readable from turning into numbers
    quotes = pd.DataFrame({
        "asof_date": files.read_dates(table[columns["date"]]),
        "expiration": expiration.map(datetime.date.isoformat, na_action="ignore").astype("object"),
        "strike": strike.where((strike > 0) & (strike < math.inf)),
        "right": table[columns["right"]].astype("object").map(labels).astype("object"),
        "bid": files.read_numbers(table[columns["bid"]]),
        "ask": files.read_numbers(table[columns["ask"]]),
    })
    if columns["timestamp"] is not None:
        quotes["timestamp"] = _read_times(table[columns["timestamp"]], timestamp_zone)
    return quotes


def _session_or_none(day):
    """The NYSE session on day, or None when the market is closed or day is outside the loaded calendar."""
    try:
        return trading_calendar.session_on(day)
    except ValueError:
        return None


def _date_and_hours_problems(column, dates, time_of_day: str) -> list:
    """Dates that cannot be read, dates that are not sessions, and sessions time_of_day falls outside of."""
    sessions = {day: _session_or_none(day) for day in sorted(set(dates.dropna()))}
    closed = [day for day, session in sessions.items() if session is None]
    problems = files.date_problems(column, dates, "a date")
    problems += files.bad_rows(column[dates.isin(closed)], "a date that is not an NYSE session of the loaded calendar")
    outside = []
    for day, session in sessions.items():
        if session is None:
            continue
        opens, closes = session.open_et.time(), session.close_et.time()
        if not opens <= trading_calendar.resolve_time_of_day(session, time_of_day) <= closes:
            outside.append(f"{day} is open {opens:%H:%M} to {closes:%H:%M}")
    if outside:
        problems.append(f"time of day {time_of_day!r} is outside {len(outside)} session(s): "
                        f"{files.listed(outside, len(outside))}")
    return problems


def _repeated_contracts(quotes) -> pd.Series:
    """Date, expiration, strike and right as one text for every row that shares all four with another row."""
    key = ["asof_date", *CONTRACT_KEY]
    # a value that cannot be read is reported on its own, not as a repeat
    readable = quotes[quotes[key].notna().all(axis=1)]
    repeated = readable[readable.duplicated(key, keep=False)]
    # joined value by value: adding a text column to an object column fails on some pandas versions
    texts = [" ".join(map(str, row)) for row in repeated[key].itertuples(index=False)]
    return pd.Series(texts, index=repeated.index, dtype="object")


def _row_problems(table, quotes, columns: dict, labels: dict, time_of_day: str) -> list:
    """Every problem with the rows of one file; quotes is what _convert made of table."""
    problems = _date_and_hours_problems(table[columns["date"]], quotes["asof_date"], time_of_day)
    problems += files.date_problems(table[columns["expiration"]], quotes["expiration"], "an expiration")
    problems += files.bad_rows(table.loc[quotes["strike"].isna(), columns["strike"]],
                               "a strike that is not a finite number above 0 after the divisor")
    problems += files.bad_rows(table.loc[quotes["right"].isna(), columns["right"]],
                               f"a right that is none of {list(labels)}")
    for side, label in (("bid", "a bid"), ("ask", "an ask")):
        given = table[columns[side]]
        # an empty bid or ask is allowed: the density step marks the quote and never uses it
        problems += files.bad_rows(given[given.notna() & quotes[side].isna()], f"{label} that is not a finite number")
    if columns["timestamp"] is not None:
        problems += files.bad_rows(table.loc[quotes["timestamp"].isna(), columns["timestamp"]],
                                   "a quote time that is not a timestamp or text YYYY-MM-DD HH:MM:SS")
    return problems + files.bad_rows(_repeated_contracts(quotes), "a contract that is there more than once on its date")


def _load_file(file: Path, columns: dict, root: str, labels: dict, strike_divisor, timestamp_zone: str,
               time_of_day: str) -> tuple:
    """The converted rows of root and the dates of the other rows; raise one ValueError listing every problem."""
    table = files.read_columns(file, list(dict.fromkeys(name for name in columns.values() if name is not None)))
    is_root = _is_root(table, columns, root)
    other_dates = files.read_dates(table.loc[~is_root, columns["date"]])
    table = table[is_root]
    quotes = _convert(table, columns, labels, strike_divisor, timestamp_zone)
    problems = _row_problems(table, quotes, columns, labels, time_of_day)
    if problems:
        raise ValueError(f"{file.name} has problems, so none of its sessions is stored:\n  " + "\n  ".join(problems))
    # typed only after the checks: on some pandas versions astype("str") turns a missing value into text
    return quotes.astype({"expiration": "str", "right": "str"}), other_dates


def _session_frame(rows, root: str, asof_et: datetime.datetime) -> pd.DataFrame:
    """One session's rows as QUOTE_COLUMNS; with no quote times of their own they take the snapshot time."""
    frame = rows.assign(root=root, settle=SETTLEMENT[root], asof_time_et=asof_et.strftime(ASOF_FORMAT))
    if "timestamp" not in frame.columns:
        frame["timestamp"] = asof_et
    return frame[QUOTE_COLUMNS]


def _left_out_text(left_out: dict) -> str:
    """Rows left out per reason, e.g. 'left out 760 beyond max_dte, 1072 settled'; empty if none."""
    parts = [f"{count} {reason}" for reason, count in left_out.items() if count]
    return "left out " + ", ".join(parts) if parts else ""


def _store_session(data_dir, root: str, day, rows, other_root_rows: int, time_of_day: str, max_dte: int,
                   overwrite: bool) -> tuple[dict, dict, int]:
    """Write one session's live contracts; returns its manifest row, rows left out per reason and quotes timed late."""
    started = time.perf_counter()
    session = trading_calendar.session_on(day)
    asof_et = trading_calendar.asof_timestamp(day, trading_calendar.resolve_time_of_day(session, time_of_day))
    frame = _session_frame(rows, root, asof_et)
    kept, dropped = enforce_window(frame, root, session, asof_et.strftime(ASOF_FORMAT), max_dte)
    left_out = {OTHER_ROOTS: other_root_rows, **dropped}
    row = {
        "asset": ASSET, "symbol": root, "name": NAME, "date": day, "mode": storage.IMPORT_MODE, "status": "empty",
        "rows": 0, "expiries": "", "file": "",
        "pulled_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "seconds": 0.0, "message": _left_out_text(left_out),
    }
    if not kept.empty:
        file = storage.write(data_dir, kept, ASSET, root, NAME, day, overwrite=overwrite)
        row.update(status="ok", rows=len(kept), expiries=int(kept["expiration"].nunique()),
                   file=file.relative_to(Path(data_dir)).as_posix())
    row["seconds"] = round(time.perf_counter() - started, 2)
    return row, left_out, int((kept["timestamp"] > asof_et).sum())


def _first_line(root: str, source: Path, dates_per_file: dict, not_read: list, time_of_day: str, max_dte: int,
                quote_times: str) -> str:
    """What is imported from where, the settings that decide which rows are kept, and the names that are not read."""
    days = sorted(day for dates in dates_per_file.values() for day in dates)
    span = f", {days[0]} to {days[-1]}" if days else ""
    line = (f"import {root} quotes from {source}: {len(dates_per_file)} file(s), {len(days)} session(s){span}; "
            f"time of day {time_of_day}, max_dte {max_dte}, quote times from the {quote_times}")
    return line + (f"; not read: {', '.join(not_read)}" if not_read else "")


def _print_session(row: dict, late_count: int) -> None:
    """One line for a session: status, rows, expiries, seconds, rows left out and quotes timed after the snapshot."""
    line = (f"{row['date']}  {row['symbol']:5s}  {row['status']:7s}  rows {row['rows']:>7}  "
            f"expiries {row['expiries']:>3}  {row['seconds']:7.2f} s")
    notes = [row["message"]] if row["message"] else []
    if late_count:
        notes.append(f"{late_count} quote(s) timed after the snapshot")
    print(line + ("  " + "; ".join(notes) if notes else ""))


def _print_summary(counts: collections.Counter, left_out: collections.Counter, seconds: float) -> None:
    """Sessions by outcome, rows stored, rows left out per reason and the run's seconds."""
    print(f"done: ok {counts['ok']}, empty {counts['empty']}, {STORED} {counts[STORED]}; rows stored {counts['rows']}; "
          f"{_left_out_text(left_out) or 'no row left out'}; {seconds:.1f} s")


def run(data_dir, source, root: str, time_of_day: str, max_dte: int, columns: dict, call_label, put_label,
        strike_divisor, timestamp_zone: str, overwrite: bool) -> dict:
    """Check the source's files and store every session of root they hold; returns the summary counts."""
    started = time.perf_counter()
    source = Path(source)
    _check_settings(source, root, time_of_day, max_dte, columns, call_label, put_label, strike_divisor,
                    timestamp_zone, overwrite)
    source_files, not_read = _source_files(source)
    dates_per_file = _dates_per_file(source_files, columns, root)
    quote_times = "snapshot" if columns["timestamp"] is None else "file"
    print(_first_line(root, source, dates_per_file, not_read, time_of_day, max_dte, quote_times))
    spec = {"method": METHOD, "args": {"time_of_day": time_of_day, "max_dte": max_dte, "quote_times": quote_times}}
    labels = dict(zip((call_label, put_label), RIGHTS))
    counts, left_out = collections.Counter(), collections.Counter()
    for file in source_files:
        quotes, other_dates = _load_file(file, columns, root, labels, strike_divisor, timestamp_zone, time_of_day)
        # rows of other roots count for the run even on a date that holds no row of root
        left_out[OTHER_ROOTS] += len(other_dates)
        if quotes.empty:
            continue
        storage.ensure_spec(data_dir, ASSET, root, NAME, spec)
        other_rows = other_dates.value_counts()
        for day, rows in quotes.groupby("asof_date"):
            if not overwrite and storage.has(data_dir, ASSET, root, NAME, day):
                counts[STORED] += 1
                continue
            row, session_left_out, late_count = _store_session(
                data_dir, root, day, rows, int(other_rows.get(day, 0)), time_of_day, max_dte, overwrite
            )
            storage.append_manifest(data_dir, row)
            _print_session(row, late_count)
            counts.update({row["status"]: 1, "rows": row["rows"]})
            left_out.update({reason: count for reason, count in session_left_out.items() if reason != OTHER_ROOTS})
    _print_summary(counts, left_out, time.perf_counter() - started)
    return {label: counts[label] for label in SUMMARY_COUNTS}
