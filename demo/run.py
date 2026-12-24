"""The demo from start to end: build the market, bring it in, fit it, compare it with the truth and score it."""
import json
import numbers
import time
from pathlib import Path

from datapull import storage, trading_calendar
from datapull.roots import UNDERLYING
from demo import market, recovery
from evaluation import closes, measures, sample
from evaluation import run as evaluation_run
from evaluation import store as evaluation_store
from ingest import close_series, option_quotes
from rnd import pipeline, store
from rnd import run as rnd_run

# the demo's one name for its density run, its evaluation, its closes set and its folder under the outputs
NAME = "demo"
ROOT = "DEMO"
INDEX = UNDERLYING[ROOT]
# the evaluation reads the close series called "daily"
SERIES = "daily"
METHOD = "demo.market.write_source"
# the source files and the record of the market settings lie in <output_dir>/demo/market/source
SOURCE = (NAME, "market", "source")
RECOVERY_FOLDER = "recovery"
EXPIRIES_FILE = "expiries.csv"
FIGURE_FILE = "densities.png"
# 2_accuracy.ipynb has tables of the distances up to this one
LAST_SHORT_DISTANCE = 10
# one made-up year holds too few independent outcomes to score longer distances
LAST_SCORED_DISTANCE = 21


def _problem(check, *args) -> list:
    """The message of the ValueError check raises, as a one-item list; empty when it passes."""
    try:
        check(*args)
    except ValueError as error:
        return [str(error).replace("\n", "\n  ")]
    return []


def _check_settings(market_settings, settings, rules, position_clip, measure_settings, figures) -> None:
    """Raise one ValueError listing every problem with the settings, so that no step stops halfway on one."""
    problems = _problem(market.validate_settings, market_settings) + _problem(pipeline.validate_settings, settings)
    problems += _problem(sample.validate_rules, rules) + _problem(measures.validate_settings, measure_settings)
    if isinstance(position_clip, bool) or not isinstance(position_clip, numbers.Real) or not 0 < position_clip < 0.5:
        problems.append(f"position_clip must be a number strictly between 0 and 0.5, got {position_clip!r}")
    if not isinstance(figures, bool):
        problems.append(f"figures must be True or False, got {figures!r}")
    if problems:
        raise ValueError("demo settings have problems:\n  " + "\n  ".join(problems))


def _folders(data_dir, output_dir) -> dict:
    """Every folder the demo fills, by what it holds."""
    return {
        "source files and comparison": Path(output_dir) / NAME,
        "quotes": Path(data_dir) / option_quotes.ASSET / ROOT,
        "closes": Path(data_dir) / storage.SERIES_ASSET / INDEX,
        "densities": store.run_folder(output_dir, NAME),
        "closes set": closes.folder(output_dir) / closes.ASSET / INDEX,
        "scores": Path(output_dir) / evaluation_store.EVALUATION_FOLDER / NAME,
    }


def _ensure_market(data_dir, output_dir, market_settings: dict) -> None:
    """Save the market settings on first use; raise when a demo is stored whose settings differ or are not known."""
    spec = {"method": METHOD, "args": market_settings}
    try:
        stored = storage.read_spec(output_dir, *SOURCE)
    except FileNotFoundError:
        stored = None
    present = [str(folder) for folder in _folders(data_dir, output_dir).values() if folder.exists()]
    # through JSON, so that a tuple compares as the list it is stored as
    if present and stored != json.loads(json.dumps(spec)):
        reason = "without the record of its market settings" if stored is None else "with other market settings"
        raise ValueError(f"a demo is already stored {reason}; to build this one, remove these folders:\n  "
                         + "\n  ".join(present))
    storage.ensure_spec(output_dir, *SOURCE, spec)


def _bring_in(data_dir, source: Path, path, market_settings: dict) -> None:
    """Store the closes and the quotes of the source files in data_dir, as the two import scripts do."""
    if storage.series_path(data_dir, INDEX, SERIES).exists():
        print(f"closes {INDEX} {SERIES}: kept as stored")
    else:
        close_series.run(data_dir=data_dir, source=source / market.CLOSES_FILE, symbol=INDEX, series_name=SERIES,
                         columns=market.CLOSE_COLUMNS, overwrite=False)
    days, last = list(path.index), max(market_settings["expiry_distances"])
    # the longest expiry in calendar days, so that no contract is left out
    max_dte = max(trading_calendar.calendar_days(day, expiry) for day, expiry in zip(days, days[last:]))
    option_quotes.run(data_dir=data_dir, source=source / market.QUOTES_FOLDER, root=ROOT, time_of_day="close",
                      max_dte=max_dte, columns=market.QUOTE_COLUMNS, call_label=market.CALL_LABEL,
                      put_label=market.PUT_LABEL, strike_divisor=1, timestamp_zone=str(trading_calendar.EASTERN),
                      overwrite=False)


def _compare(output_dir, path, market_settings: dict) -> None:
    """Save the comparison of every fitted expiry with the truth and the figure, and print the table by distance."""
    slices = store.load_slices(output_dir, NAME, ROOT, market_settings["start"], market_settings["end"])
    folder = Path(output_dir) / NAME / RECOVERY_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    expiries = recovery.by_expiry(slices, path, market_settings)
    expiries.to_csv(folder / EXPIRIES_FILE, index=False)
    recovery.density_figure(slices, path, market_settings, folder / FIGURE_FILE)
    print("fitted against true: largest difference in the probability of ending at or below a strike, and in the forward")
    print(recovery.by_distance(expiries).to_string(index=False, float_format="{:.6f}".format))
    print(f"wrote {folder / EXPIRIES_FILE} and {folder / FIGURE_FILE}")


def _score(data_dir, output_dir, path, market_settings: dict, rules: dict, position_clip: float,
           measure_settings: dict, figures: bool) -> None:
    """Score the densities against the made-up closes, in one block of all trade dates."""
    start, end = market_settings["start"], market_settings["end"]
    # the history runs to the last expiry, so that every expiry has its close
    evaluation_run.run(data_dir=data_dir, output_dir=output_dir, evaluation_name=NAME, source_run=NAME, roots=[ROOT],
                       index_symbol=INDEX, history_start=start, history_end=path.index[-1].isoformat(),
                       closes_name=NAME, close_sources=[(closes.YAHOO, INDEX, SERIES)], excluded_closes=[], rules=rules,
                       position_clip=position_clip, blocks=[(start, end)], measure_settings=measure_settings,
                       figures=figures)
    print("read these scores with care: one made-up year is a single draw of the index, and the long distances rest on "
          "very few independent outcomes")


def _print_where(data_dir, output_dir, market_settings: dict) -> None:
    """Where everything is, and the names that show the demo in the first two notebooks."""
    print("the demo is stored in:")
    for label, folder in _folders(data_dir, output_dir).items():
        print(f"  {label}: {folder}")
    window = (market_settings["start"], market_settings["end"])
    distances = market_settings["expiry_distances"]
    last_trade_date = trading_calendar.sessions_between(*window)[-1].date.isoformat()
    names = {
        "1_density.ipynb": {"RUN_NAME": NAME, "ROOT": ROOT, "EVALUATION_NAME": NAME, "HISTORY": window,
                            "SESSION": last_trade_date, "CORE_DISTANCES": distances},
        "2_accuracy.ipynb": {"EVALUATION_NAME": NAME, "SOURCE_RUN": NAME, "RAW_WINDOW": window, "COMPARE_WINDOW": window,
                             "CORE_DISTANCES": [value for value in distances if value <= LAST_SCORED_DISTANCE],
                             "SHORT_DISTANCES": [value for value in distances if value <= LAST_SHORT_DISTANCE],
                             "LAST_DISTANCE": LAST_SCORED_DISTANCE},
    }
    for notebook, values in names.items():
        print(f"to look at it in {notebook}, set in the first cell:")
        for name, value in values.items():
            print(f"  {name} = {json.dumps(value) if isinstance(value, str) else value}")


def run(data_dir, output_dir, market_settings: dict, settings: dict, rules: dict, position_clip: float,
        measure_settings: dict, figures: bool) -> None:
    """Build, bring in, fit, compare and score the made-up market; whatever is stored already is kept."""
    started = time.perf_counter()
    _check_settings(market_settings, settings, rules, position_clip, measure_settings, figures)
    _ensure_market(data_dir, output_dir, market_settings)
    source = Path(output_dir).joinpath(*SOURCE)
    path = market.closes(market_settings)
    print("demo 1 of 5: build the market")
    market.write_source(source, path, market_settings)
    print("demo 2 of 5: bring in the closes and the quotes")
    _bring_in(data_dir, source, path, market_settings)
    print("demo 3 of 5: fit the densities")
    rnd_run.run(data_dir=data_dir, output_dir=output_dir, run_name=NAME, roots=[ROOT], start=market_settings["start"],
                end=market_settings["end"], settings=settings, expirations=rnd_run.ALL_EXPIRATIONS, figures=figures,
                overwrite=False)
    print("demo 4 of 5: compare the fitted densities with the true ones")
    _compare(output_dir, path, market_settings)
    print("demo 5 of 5: score the densities against the made-up closes")
    _score(data_dir, output_dir, path, market_settings, rules, position_clip, measure_settings, figures)
    print(f"done: {time.perf_counter() - started:.1f} s")
    _print_where(data_dir, output_dir, market_settings)
