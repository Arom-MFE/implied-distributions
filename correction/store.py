"""Store and read a correction's curves, corrected rows and block results, beside the evaluation sources."""
from pathlib import Path

import pandas as pd

from datapull import storage, trading_calendar
from evaluation import measures, rows
from evaluation import store as evaluation_store

ASSET = "options"
NAME = "curves"
METHOD = "correction.run.run"
# the kind of source a corrected block's spec names; evaluation.store.load_block reads this key
CORRECTED_SOURCE = "corrected"
BASELINE_FILE = "baseline_measures.csv"
# the state correction: its two tables, the run that writes them, and the method name its spec saves
STATE_NAME = "state"
FITS_NAME = "fits"
PARAMS_NAME = "params"
STATE_METHOD = "correction.run_state.run"
NORMAL_METHOD = "normal"


def source_name(source_run: str, correction_name: str) -> str:
    """The folder name of a correction: the density run, an underscore, the correction name."""
    return f"{source_run}_{correction_name}"


def raw_source_name(source_run: str) -> str:
    """The folder name of the raw source a correction starts from: the fitted density of source_run."""
    return evaluation_store.source_name(source_run, rows.FITTED)


def correction_folder(output_dir, evaluation_name: str, source_run: str, correction_name: str) -> Path:
    """<output_dir>/evaluation/<evaluation_name>/<source_run>_<correction_name>."""
    return evaluation_store.source_folder(output_dir, evaluation_name, source_name(source_run, correction_name))


def raw_roots(output_dir, evaluation_name: str, source_run: str) -> list:
    """The roots of the evaluation, read from the row tables of the raw source."""
    return evaluation_store.stored_roots(output_dir, evaluation_name, raw_source_name(source_run))


def raw_position_clip(output_dir, evaluation_name: str, source_run: str, roots: list) -> float:
    """position_clip saved in the rules spec of the raw source, the fitted density of source_run."""
    raw_name = raw_source_name(source_run)
    folder = evaluation_store.source_folder(output_dir, evaluation_name, raw_name)
    symbol = evaluation_store.roots_folder(roots)
    try:
        spec = storage.read_spec(folder, evaluation_store.ASSET, symbol, evaluation_store.NAME)
    except FileNotFoundError as error:
        raise ValueError(
            f"no row table of raw source {raw_name} for {symbol} under evaluation {evaluation_name}: {error}; "
            f"run scripts/run_evaluation.py with EVALUATION_NAME {evaluation_name} and SOURCE_RUN {source_run} first"
        ) from error
    args = spec["args"]
    if spec["method"] != evaluation_store.METHOD or args.get("source") != rows.FITTED:
        raise ValueError(f"the rows spec of {raw_name} is not a fitted row table: {spec!r}")
    return args["position_clip"]


def settings_args(evaluation_name: str, source_run: str, correction_name: str, method: str, history_start,
                  position_clip: float, settings: dict) -> dict:
    """What the curves and corrected rows depend on, saved with them."""
    # history_end is left out: a later end only adds fit dates and changes no earlier curve
    return {
        "evaluation_name": evaluation_name, "source_run": source_run, "correction_name": correction_name,
        "method": method,
        "history_start": trading_calendar.parse_date(history_start).isoformat(), "position_clip": position_clip,
        **settings,
    }


def ensure_settings(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list,
                    method: str, history_start, position_clip: float, settings: dict) -> None:
    """Save the settings with the curves and the corrected rows on first use; raise if they differ from the stored ones."""
    args = settings_args(evaluation_name, source_run, correction_name, method, history_start, position_clip, settings)
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    for name in (NAME, evaluation_store.NAME):
        storage.ensure_spec(folder, ASSET, evaluation_store.roots_folder(roots), name, {"method": METHOD, "args": args})


def write_curves(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list, curves) -> int:
    """Write one file per fit_date, replacing any stored one; returns the number of files written."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    symbol = evaluation_store.roots_folder(roots)
    written = 0
    for day, fit_date_curves in curves.groupby("fit_date", sort=False):
        storage.write(folder, fit_date_curves.reset_index(drop=True), ASSET, symbol, NAME, day, overwrite=True)
        written += 1
    return written


def load_curves(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list, start, end,
                columns=None, filters=None):
    """Stored curves with fit_date from start to end in date order; columns and filters go to read_parquet."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    return storage.load(folder, ASSET, evaluation_store.roots_folder(roots), NAME, start, end, columns, filters)


def write_rows(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list, table) -> int:
    """Write the corrected rows, one file per asof_date, replacing any stored one; returns the sessions written."""
    name = source_name(source_run, correction_name)
    return evaluation_store.write_rows(output_dir, evaluation_name, name, roots, table)


def load_rows(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list, start, end,
              columns=None, filters=None):
    """Stored corrected rows from start to end in date order; columns and filters go to read_parquet."""
    name = source_name(source_run, correction_name)
    return evaluation_store.load_rows(output_dir, evaluation_name, name, roots, start, end, columns, filters)


def raw_measure_settings(output_dir, evaluation_name: str, source_run: str, block) -> dict:
    """The measure settings stored with the raw source's results for block, validated."""
    # load_block raises, naming the block and scripts/run_evaluation.py, when the raw block is not on disk
    spec = evaluation_store.load_block(output_dir, evaluation_name, raw_source_name(source_run), block)["spec"]
    settings = {key: spec[key] for key in measures.SETTING_KEYS}
    measures.validate_settings(settings)
    return settings


def _read_table(file_path) -> pd.DataFrame:
    """One results CSV with the column types evaluation.store gives its own results tables."""
    frame = pd.read_csv(file_path)
    return frame.astype({column: kind for column, kind in evaluation_store.READ_TYPES.items() if column in frame})


def load_block(output_dir, evaluation_name: str, source_run: str, correction_name: str, block) -> dict:
    """A corrected block's results: spec, coverage, measures, bucket_shares, comparison and baseline."""
    name = source_name(source_run, correction_name)
    folder = evaluation_store.block_folder(output_dir, evaluation_name, name, block)
    if not folder.is_dir():
        raise ValueError(
            f"no results for block {block!r} of {name}: {folder} does not exist; add the block to BLOCKS in the "
            f"script that makes {name} and run it"
        )
    results = evaluation_store.load_block(output_dir, evaluation_name, name, block)
    comparison_file = folder / evaluation_store.comparison_file(raw_source_name(source_run))
    if not comparison_file.is_file():
        raise ValueError(f"{folder} holds no comparison against the raw source: {comparison_file} does not exist")
    return {**results, "comparison": _read_table(comparison_file), "baseline": _read_table(folder / BASELINE_FILE)}


def state_settings_args(evaluation_name: str, source_run: str, correction_name: str, roots: list, history_start,
                        position_clip: float, settings: dict) -> dict:
    """What the state and the fits depend on: the args settings_args gives, with the normal method, and the roots."""
    args = settings_args(evaluation_name, source_run, correction_name, NORMAL_METHOD, history_start, position_clip,
                         settings)
    return {**args, "roots": evaluation_store.table_order(roots)}


def ensure_state_settings(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list,
                          history_start, position_clip: float, settings: dict) -> None:
    """Save the settings with the state, fits, row parameters and rows on first use; raise if they differ from the stored."""
    args = state_settings_args(evaluation_name, source_run, correction_name, roots, history_start, position_clip,
                               settings)
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    for name in (STATE_NAME, FITS_NAME, PARAMS_NAME, evaluation_store.NAME):
        storage.ensure_spec(folder, ASSET, evaluation_store.roots_folder(roots), name,
                            {"method": STATE_METHOD, "args": args})


def read_state_settings(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list) -> dict:
    """The args saved with the fits of a state correction; raise when it has none."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    symbol = evaluation_store.roots_folder(roots)
    try:
        spec = storage.read_spec(folder, ASSET, symbol, FITS_NAME)
    except FileNotFoundError as error:
        raise ValueError(
            f"no stored fits of {source_name(source_run, correction_name)} for {symbol} under evaluation "
            f"{evaluation_name}: {error}; run scripts/run_state_correction.py with these names first"
        ) from error
    if spec["method"] != STATE_METHOD:
        raise ValueError(f"the fits spec of {folder} was not written by {STATE_METHOD}: {spec!r}")
    return spec["args"]


def holds_curves(output_dir, evaluation_name: str, source_run: str, correction_name: str) -> bool:
    """True when the correction folder holds a curves folder for any roots folder."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    return any(path.is_dir() for path in (folder / ASSET).glob(f"*/{NAME}"))


def _write_by_day(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list, name: str,
                  table, day_column: str) -> int:
    """Write one file per value of day_column, replacing any stored one; returns the number of files written."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    symbol = evaluation_store.roots_folder(roots)
    written = 0
    for day, day_rows in table.groupby(day_column, sort=False):
        storage.write(folder, day_rows.reset_index(drop=True), ASSET, symbol, name, day, overwrite=True)
        written += 1
    return written


def write_state(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list, state) -> int:
    """Write the state, one file per asof_date, replacing any stored one; returns the sessions written."""
    return _write_by_day(output_dir, evaluation_name, source_run, correction_name, roots, STATE_NAME, state,
                         "asof_date")


def write_fits(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list, fits) -> int:
    """Write the fits, one file per fit_date, replacing any stored one; returns the number of files written."""
    return _write_by_day(output_dir, evaluation_name, source_run, correction_name, roots, FITS_NAME, fits, "fit_date")


def load_fits(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list, start, end,
              columns=None, filters=None):
    """Stored fits with fit_date from start to end in date order; columns and filters go to read_parquet."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    return storage.load(folder, ASSET, evaluation_store.roots_folder(roots), FITS_NAME, start, end, columns, filters)


def last_fit_date(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list):
    """The latest stored fit date of a state correction, from the inventory of its folder."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    symbol = evaluation_store.roots_folder(roots)
    inventory = storage.inventory(folder)
    stored = inventory[(inventory["asset"] == ASSET) & (inventory["symbol"] == symbol)
                       & (inventory["name"] == FITS_NAME)]
    if stored.empty:
        raise ValueError(f"{folder} holds no stored fits for {symbol}; run scripts/run_state_correction.py first")
    return trading_calendar.parse_date(stored["last_date"].iloc[0])


def write_params(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list, params) -> int:
    """Write the row parameters, one file per asof_date, replacing any stored one; returns the sessions written."""
    return _write_by_day(output_dir, evaluation_name, source_run, correction_name, roots, PARAMS_NAME, params,
                         "asof_date")


def load_params(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list, start, end,
                columns=None, filters=None):
    """Stored row parameters from start to end in date order; columns and filters go to read_parquet."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    return storage.load(folder, ASSET, evaluation_store.roots_folder(roots), PARAMS_NAME, start, end, columns, filters)


def holds_state_or_fits(output_dir, evaluation_name: str, source_run: str, correction_name: str) -> bool:
    """True when the correction folder holds a state or a fits folder for any roots folder."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    return any(path.is_dir() for name in (STATE_NAME, FITS_NAME) for path in (folder / ASSET).glob(f"*/{name}"))


def has_rows(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list) -> bool:
    """True when the correction folder holds stored corrected rows for the roots folder of roots."""
    inventory = storage.inventory(correction_folder(output_dir, evaluation_name, source_run, correction_name))
    symbol = evaluation_store.roots_folder(roots)
    stored = ((inventory["asset"] == ASSET) & (inventory["symbol"] == symbol)
              & (inventory["name"] == evaluation_store.NAME))
    return bool(stored.any())


# the tilt corrections: the run that writes them and the two methods its spec can name
TILT_METHOD = "correction.run_tilt.run"
POWER_METHOD = "power"
SHARPE_METHOD = "sharpe"


def tilt_settings_args(evaluation_name: str, source_run: str, correction_name: str, method: str, roots: list,
                       history_start, position_clip: float, settings: dict) -> dict:
    """What a tilt correction's fits, row parameters and rows depend on: the args settings_args gives, and the roots."""
    args = settings_args(evaluation_name, source_run, correction_name, method, history_start, position_clip, settings)
    return {**args, "roots": evaluation_store.table_order(roots)}


def ensure_tilt_settings(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list,
                         method: str, history_start, position_clip: float, settings: dict) -> None:
    """Save the settings with the fits, row parameters and rows on first use; raise if they differ from the stored ones."""
    args = tilt_settings_args(evaluation_name, source_run, correction_name, method, roots, history_start,
                              position_clip, settings)
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    for name in (FITS_NAME, PARAMS_NAME, evaluation_store.NAME):
        storage.ensure_spec(folder, ASSET, evaluation_store.roots_folder(roots), name,
                            {"method": TILT_METHOD, "args": args})


def read_tilt_settings(output_dir, evaluation_name: str, source_run: str, correction_name: str, roots: list) -> dict:
    """The args saved with the fits of a tilt correction; raise when it has none."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    symbol = evaluation_store.roots_folder(roots)
    try:
        spec = storage.read_spec(folder, ASSET, symbol, FITS_NAME)
    except FileNotFoundError as error:
        raise ValueError(
            f"no stored fits of {source_name(source_run, correction_name)} for {symbol} under evaluation "
            f"{evaluation_name}: {error}; run scripts/run_tilt_correction.py with these names first"
        ) from error
    if spec["method"] != TILT_METHOD:
        raise ValueError(f"the fits spec of {folder} was not written by {TILT_METHOD}: {spec!r}")
    return spec["args"]


def holds_state(output_dir, evaluation_name: str, source_run: str, correction_name: str) -> bool:
    """True when the correction folder holds a state folder for any roots folder."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    return any(path.is_dir() for path in (folder / ASSET).glob(f"*/{STATE_NAME}"))


def holds_tilt(output_dir, evaluation_name: str, source_run: str, correction_name: str) -> bool:
    """True when a fits folder of the correction holds a spec written by the tilt run."""
    folder = correction_folder(output_dir, evaluation_name, source_run, correction_name)
    for spec_file in (folder / ASSET).glob(f"*/{FITS_NAME}/{storage.SPEC_FILE}"):
        symbol = spec_file.parent.parent.name
        if storage.read_spec(folder, ASSET, symbol, FITS_NAME)["method"] == TILT_METHOD:
            return True
    return False
