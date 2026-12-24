"""Which raw rows get a benchmark value, the benchmark row table of one trade date, and the guards on it."""
import numpy as np
import pandas as pd

from correction import apply
from evaluation import positions

NO_CLOSE = "no close"
PAST_HORIZON = "past the horizon"
NO_SPOT = "no spot"
NO_FIT = "no fit in force"
VALUED = "valued"
REASONS = (NO_CLOSE, PAST_HORIZON, NO_SPOT, NO_FIT, VALUED)
LISTED_CASES = 10


def reasons(raw_rows, first_fit_date) -> pd.Series:
    """Why each row gets a value or not; the first reason that applies wins."""
    no_fit = raw_rows["asof_date"] < first_fit_date
    conditions = [~raw_rows["has_close"], ~raw_rows["within_horizon"], raw_rows["spot"].isna(), no_fit]
    chosen = np.select([np.asarray(condition, dtype=bool) for condition in conditions], list(REASONS[:-1]), VALUED)
    return pd.Series(chosen, index=raw_rows.index)


def _cases(frame) -> str:
    """The keys of the first few rows of frame."""
    keys = frame[apply.KEY_COLUMNS].head(LISTED_CASES).astype(str)
    return "; ".join(" ".join(values) for values in keys.itertuples(index=False))


def targets(raw_rows, valued) -> dict:
    """Distance and target log returns of the valued rows; raise naming rows whose close, spot or distance is unusable."""
    chosen = raw_rows[valued]
    usable = (np.isfinite(chosen["close"]) & (chosen["close"] > 0) & np.isfinite(chosen["spot"]) & (chosen["spot"] > 0)
              & (chosen["sessions_to_expiry"] >= 1))
    if not usable.all():
        raise ValueError(f"{int((~usable).sum())} valued row(s) have a close or spot that is not finite and positive "
                         f"or a distance below one session: {_cases(chosen[~usable])}")
    forward = chosen["forward"].to_numpy(dtype=float)
    spot = chosen["spot"].to_numpy(dtype=float)
    return {
        "distance": chosen["sessions_to_expiry"].to_numpy(dtype=int),
        "close_target": np.log(chosen["close"].to_numpy(dtype=float) / spot),
        "forward_target": np.where(np.isfinite(forward), np.log(forward / spot), np.nan),
    }


def assemble(raw_rows, valued, values: dict, position_clip: float) -> pd.DataFrame:
    """The raw rows with the benchmark's positions on valued rows; elsewhere positions missing and flags off."""
    chosen = raw_rows[valued]
    density = np.asarray(values["density"], dtype=float)
    bad = ~(np.isfinite(density) & (density > 0))
    if bad.any():
        raise ValueError(f"{int(bad.sum())} row(s) have a density that is not positive and finite: "
                         f"{_cases(chosen[bad])}")
    table = raw_rows.copy()
    for column in apply.POSITION_COLUMNS:
        table[column] = np.nan
    mask = np.asarray(valued, dtype=bool)
    table.loc[mask, "u"] = values["u"]
    table.loc[mask, "z"] = positions.normal_score(values["u"], position_clip)
    # density of the close: density of the log return over the close
    table.loc[mask, "log_density"] = np.log(density / chosen["close"].to_numpy(dtype=float))
    table.loc[mask, "q_forward"] = values["q_forward"]
    table.loc[mask, "q_spot"] = values["q_spot"]
    for flag in apply.FLAG_COLUMNS:
        table.loc[~mask, flag] = False
    return table


def kept_problems(raw_rows, table) -> list:
    """What a benchmark table must keep from the raw one: columns, types, keys in order, every other value; flags only off."""
    if list(table.columns) != list(raw_rows.columns) or list(table.dtypes) != list(raw_rows.dtypes):
        return ["columns or their types differ from the raw table's"]
    keys, raw_keys = table[apply.KEY_COLUMNS].reset_index(drop=True), raw_rows[apply.KEY_COLUMNS].reset_index(drop=True)
    if not keys.equals(raw_keys):
        return ["keys or their order differ from the raw table's"]
    problems = []
    changed = apply.POSITION_COLUMNS + apply.FLAG_COLUMNS
    for column in [column for column in raw_rows.columns if column not in changed]:
        if not table[column].reset_index(drop=True).equals(raw_rows[column].reset_index(drop=True)):
            problems.append(f"column {column} differs from the raw table's")
    for flag in apply.FLAG_COLUMNS:
        turned_on = table[flag].to_numpy() & ~raw_rows[flag].to_numpy()
        if turned_on.any():
            problems.append(f"{flag} is turned on for {int(turned_on.sum())} row(s): {_cases(table[turned_on])}")
    return problems


def table_problems(raw_rows, table, valued) -> list:
    """What the benchmark table must keep from the raw one, and what its valued and other rows must hold."""
    problems = kept_problems(raw_rows, table)
    if problems:
        return problems
    mask = np.asarray(valued, dtype=bool)
    positions_missing = table.loc[mask, ["u", "z", "log_density", "q_spot"]].isna().any(axis=1)
    if positions_missing.any():
        problems.append(f"{int(positions_missing.sum())} valued row(s) miss a position: "
                        f"{_cases(table[mask][positions_missing.to_numpy()])}")
    others = table[~mask]
    if others[apply.POSITION_COLUMNS].notna().any().any() or others[apply.FLAG_COLUMNS].any().any():
        problems.append("rows without a value hold a position or a sample flag")
    return problems


def check_table(raw_rows, table, valued, trade_date) -> None:
    """Raise listing every problem of one trade date's benchmark table."""
    problems = table_problems(raw_rows, table, valued)
    if problems:
        raise ValueError(f"benchmark rows of {trade_date}:\n  " + "\n  ".join(problems))


def check_no_look_ahead(trade_date, fit: dict, last_return_date) -> None:
    """Raise unless the fit came before the trade date, from returns before its fit date, and the pool ends on the date."""
    problems = []
    if not fit["fit_date"] <= trade_date:
        problems.append(f"fit date {fit['fit_date']} is after the trade date")
    if not fit["last_return_date"] < fit["fit_date"]:
        problems.append(f"the fit's last return {fit['last_return_date']} is not before its fit date {fit['fit_date']}")
    if last_return_date != trade_date:
        problems.append(f"the returns given end on {last_return_date}, not on the trade date")
    if problems:
        raise ValueError(f"trade date {trade_date}: " + "; ".join(problems))
