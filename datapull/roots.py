"""Option roots: how each settles and on which index, and the rule that keeps only live contracts in a file."""
import pandas as pd

from datapull import trading_calendar
from datapull.trading_calendar import Session

SETTLEMENT = {
    "SPX": "AM", "SPXW": "PM", "SPXPM": "PM", "SPXQ": "PM",
    # the made-up market of scripts/run_demo.py
    "DEMO": "PM",
}
# the index each option root settles on
UNDERLYING = {"SPX": "SPX", "SPXW": "SPX", "SPXPM": "SPX", "SPXQ": "SPX", "DEMO": "DEMO"}
# why an option row falls outside the contract window, in the order the rules are applied
WINDOW_REASONS = ("beyond max_dte", "expiration not a session", "settled")


def _window_reason(expiration, settle: str, session: Session, asof_et, max_dte: int) -> str:
    """Why contracts with this expiration are outside the window, or an empty string to keep them."""
    # inclusive and to the expiration as listed, as the server applies max_dte
    if trading_calendar.calendar_days(session.date, expiration) > max_dte:
        return "beyond max_dte"
    try:
        trading_calendar.settlement_date(expiration)
    except trading_calendar.NoSettlementSession:
        # neither a session nor a Saturday; a date outside the loaded calendar still raises
        return "expiration not a session"
    if trading_calendar.settlement_time(expiration, settle) <= asof_et:
        return "settled"
    return ""


def enforce_window(df: pd.DataFrame, root: str, session: Session, asof_hhmm: str, max_dte: int
                   ) -> tuple[pd.DataFrame, dict[str, int]]:
    """Rows of live contracts in the window, and the rows dropped per reason in WINDOW_REASONS order."""
    if "expiration" not in df.columns:
        raise ValueError(f"cannot apply the contract window without an expiration column; columns are {list(df.columns)}")
    if root not in SETTLEMENT:
        raise ValueError(f"option root {root!r} has no settle type; known roots are {sorted(SETTLEMENT)}")
    asof_et = trading_calendar.asof_timestamp(session.date, asof_hhmm)
    # judge each expiration once: a frame has tens of expirations and thousands of rows
    reason_by_expiration = {
        expiration: _window_reason(expiration, SETTLEMENT[root], session, asof_et, max_dte)
        for expiration in df["expiration"].unique()
    }
    reasons = df["expiration"].map(reason_by_expiration)
    dropped = {reason: int((reasons == reason).sum()) for reason in WINDOW_REASONS}
    return df[reasons == ""], dropped
