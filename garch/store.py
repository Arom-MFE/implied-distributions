"""Store and read the model's fits and daily state, and the benchmark rows as one more source of an evaluation."""
from pathlib import Path

import pandas as pd

from correction import store as correction_store
from datapull import storage, trading_calendar
from evaluation import store as evaluation_store

MODEL_FOLDER = "garch"
ASSET = "index"
FITS_NAME = "fits"
DAILY_NAME = "daily"
METHOD = "garch.run.run"
# the kind of source a benchmark block's spec names
BENCHMARK_SOURCE = "benchmark"


def model_folder(output_dir, run_name: str) -> Path:
    """<output_dir>/garch/<run_name>, holding index/<symbol>/fits and index/<symbol>/daily."""
    return Path(output_dir) / MODEL_FOLDER / run_name


def benchmark_name(source_run: str, run_name: str) -> str:
    """The folder name of the benchmark rows in the evaluation, in the pattern a correction's folder has."""
    return correction_store.source_name(source_run, run_name)


def benchmark_folder(output_dir, evaluation_name: str, source_run: str, run_name: str) -> Path:
    """<output_dir>/evaluation/<evaluation_name>/<source_run>_<run_name>."""
    return evaluation_store.source_folder(output_dir, evaluation_name, benchmark_name(source_run, run_name))


def model_spec(settings: dict) -> dict:
    """The spec saved with the fits and the daily state: the model settings alone."""
    return {"method": METHOD, "args": dict(settings)}


def rows_args(settings: dict, run_name: str, evaluation_name: str, source_run: str, roots: list,
              position_clip: float) -> dict:
    """What the benchmark rows depend on: the model settings, the names, the roots and position_clip."""
    return {**settings, "run_name": run_name, "evaluation_name": evaluation_name, "source_run": source_run,
            "roots": evaluation_store.table_order(roots), "position_clip": position_clip}


def spec_problems(output_dir, run_name: str, symbol: str, evaluation_name: str, source_run: str, roots: list,
                  settings: dict, position_clip: float) -> list:
    """What ensure_specs would refuse, read only; empty when the stored specs match or none are stored."""
    folder = model_folder(output_dir, run_name)
    problems = []
    for name in (FITS_NAME, DAILY_NAME):
        problems += evaluation_store.spec_problem(folder, ASSET, symbol, name, model_spec(settings))
    rows_spec = {"method": METHOD, "args": rows_args(settings, run_name, evaluation_name, source_run, roots,
                                                      position_clip)}
    problems += evaluation_store.spec_problem(benchmark_folder(output_dir, evaluation_name, source_run, run_name),
                                              evaluation_store.ASSET, evaluation_store.roots_folder(roots),
                                              evaluation_store.NAME, rows_spec)
    return problems


def ensure_specs(output_dir, run_name: str, symbol: str, evaluation_name: str, source_run: str, roots: list,
                 settings: dict, position_clip: float) -> None:
    """Save the specs of the fits, the daily state and the benchmark rows on first use; raise if one differs."""
    folder = model_folder(output_dir, run_name)
    for name in (FITS_NAME, DAILY_NAME):
        storage.ensure_spec(folder, ASSET, symbol, name, model_spec(settings))
    rows_spec = {"method": METHOD, "args": rows_args(settings, run_name, evaluation_name, source_run, roots,
                                                      position_clip)}
    storage.ensure_spec(benchmark_folder(output_dir, evaluation_name, source_run, run_name), evaluation_store.ASSET,
                        evaluation_store.roots_folder(roots), evaluation_store.NAME, rows_spec)


def other_symbols(output_dir, run_name: str, symbol: str) -> list:
    """Symbols other than symbol that the model folder of run_name holds."""
    index_folder = model_folder(output_dir, run_name) / ASSET
    return sorted(path.name for path in index_folder.glob("*") if path.is_dir() and path.name != symbol)


def has_fit(output_dir, run_name: str, symbol: str, fit_date) -> bool:
    """True when the fit of fit_date is stored."""
    return storage.has(model_folder(output_dir, run_name), ASSET, symbol, FITS_NAME, fit_date)


def write_fit(output_dir, run_name: str, symbol: str, fit: dict, overwrite: bool) -> None:
    """Write one fit row under its fit date."""
    storage.write(model_folder(output_dir, run_name), pd.DataFrame([fit]), ASSET, symbol, FITS_NAME, fit["fit_date"],
                  overwrite=overwrite)


def load_fits(output_dir, run_name: str, symbol: str, start, end) -> pd.DataFrame:
    """Stored fits with fit_date from start to end, in date order."""
    return storage.load(model_folder(output_dir, run_name), ASSET, symbol, FITS_NAME, start, end)


def has_daily(output_dir, run_name: str, symbol: str, day) -> bool:
    """True when the daily state of day is stored."""
    return storage.has(model_folder(output_dir, run_name), ASSET, symbol, DAILY_NAME, day)


def write_daily(output_dir, run_name: str, symbol: str, state: pd.DataFrame, overwrite: bool) -> None:
    """Write one trade date's state row."""
    day = trading_calendar.parse_date(state["asof_date"].iloc[0])
    storage.write(model_folder(output_dir, run_name), state, ASSET, symbol, DAILY_NAME, day, overwrite=overwrite)


def load_daily(output_dir, run_name: str, symbol: str, start, end) -> pd.DataFrame:
    """Stored daily state from start to end, in date order."""
    return storage.load(model_folder(output_dir, run_name), ASSET, symbol, DAILY_NAME, start, end)


def has_rows(output_dir, evaluation_name: str, source_run: str, run_name: str, roots: list, day) -> bool:
    """True when the benchmark rows of day are stored, which means the trade date is complete."""
    folder = benchmark_folder(output_dir, evaluation_name, source_run, run_name)
    return storage.has(folder, evaluation_store.ASSET, evaluation_store.roots_folder(roots), evaluation_store.NAME, day)


def has_raw_rows(output_dir, evaluation_name: str, source_run: str, roots: list, day) -> bool:
    """True when the raw source of source_run holds rows for day."""
    folder = evaluation_store.source_folder(output_dir, evaluation_name, correction_store.raw_source_name(source_run))
    return storage.has(folder, evaluation_store.ASSET, evaluation_store.roots_folder(roots), evaluation_store.NAME, day)


def write_rows(output_dir, evaluation_name: str, source_run: str, run_name: str, roots: list, day, table,
               overwrite: bool) -> None:
    """Write one trade date's benchmark rows."""
    folder = benchmark_folder(output_dir, evaluation_name, source_run, run_name)
    storage.write(folder, table, evaluation_store.ASSET, evaluation_store.roots_folder(roots), evaluation_store.NAME,
                  day, overwrite=overwrite)


def load_rows(output_dir, evaluation_name: str, source_run: str, run_name: str, roots: list, start, end):
    """Stored benchmark rows from start to end, in date order."""
    return correction_store.load_rows(output_dir, evaluation_name, source_run, run_name, roots, start, end)
