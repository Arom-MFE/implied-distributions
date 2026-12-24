# Configuration

The settings of every script, in the order the scripts run, and the settings behind each run of the paper. The tables that the scripts write are described in the [data reference](data_reference.md).

## Contents

- [Common rules](#common-rules)
- [Demo](#demo)
- [Data pull](#data-pull)
- [Quote import](#quote-import)
- [Close import](#close-import)
- [Densities](#densities)
- [Close check](#close-check)
- [Evaluation](#evaluation)
- [Beta curve](#beta-curve)
- [Calendar regression](#calendar-regression)
- [Tilts](#tilts)
- [Benchmark](#benchmark)
- [Pooled gains](#pooled-gains)
- [Price of risk](#price-of-risk)
- [Large index moves](#large-index-moves)
- [Runs of the paper](#runs-of-the-paper)

## Common rules

- The settings are the names in capitals at the top of a script. Edit them there and run the script from the repository root.
- Names of runs, evaluations, corrections and studies use lowercase letters, digits and underscores. Dates are text, `"YYYY-MM-DD"`. Horizons are in trading days.
- A script checks all its settings first and lists every problem at once.
- The settings that a result depends on are saved next to it in `_spec.json`. A run under a stored name with other settings stops before it writes; give it a new name.
- A file is written under a temporary name and renamed when it is complete, so a stopped run leaves no partial file. Start the script again to go on.
- Block results are replaced as a whole on every run.

## Demo

Builds a made-up market with a known density, imports its quotes and closes, fits the densities, compares them with the true ones and scores them.

```
venv/bin/python scripts/run_demo.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `START` | `"2024-01-02"` | first trade date |
| `END` | `"2024-12-31"` | last trade date |
| `SEED` | `1` | seed of the index path and the quote noise |
| `FIRST_CLOSE` | `1000.0` | index close on the session before `START` |
| `EXPIRY_DISTANCES` | `[1, 5, 10, 21, 42, 63, 126]` | horizons listed on every trade date, in trading days |
| `CALM_SHARE` | `0.95` | share of calm days; the others are rough |
| `CALM_VOL` | `0.007` | standard deviation of the log return on a calm day |
| `ROUGH_VOL` | `0.025` | the same on a rough day |
| `ROUGH_MEAN` | `-0.01` | mean log return on a rough day |
| `STRIKE_STEP` | `2.5` | distance between strikes, in index points |
| `STRIKE_RANGE` | `(0.5, 1.5)` | lowest and highest strike, as multiples of the close |
| `TICK` | `0.05` | smallest price step, in index points |
| `HALF_SPREAD` | `0.01` | half the bid-ask spread as a share of the true price; at least one tick |
| `MID_NOISE` | `0.5` | largest error of a mid price, as a share of the half spread |
| `MIN_BID` | `0.05` | as in [Densities](#densities) |
| `MAX_QUOTE_AGE_SECONDS` | `300` | as in [Densities](#densities) |
| `FORWARD_PAIRS` | `10` | as in [Densities](#densities) |
| `MIN_POINTS_PER_SIDE` | `5` | as in [Densities](#densities) |
| `SMILE` | `"svi"` | as in [Densities](#densities) |
| `FIT_OBJECTIVE` | `"vol"` | as in [Densities](#densities) |
| `BUTTERFLY_PENALTY` | `1e6` | as in [Densities](#densities) |
| `MAX_PARITY_RMSE_OVER_FORWARD` | `0.0025` | as in [Evaluation](#evaluation) |
| `MAX_RMS_VOL_ERROR_PCT` | `3` | as in [Evaluation](#evaluation) |
| `MAX_ABS_VARIANCE_GAP_PCT` | `15` | as in [Evaluation](#evaluation) |
| `MIN_DISCOUNT` | `0.9` | as in [Evaluation](#evaluation) |
| `MIN_SHARE_OK_PER_SESSION` | `0.7` | as in [Evaluation](#evaluation) |
| `EXCLUDED_SESSIONS` | `[]` | as in [Evaluation](#evaluation) |
| `MAX_CALENDAR_DAYS` | `365` | as in [Evaluation](#evaluation) |
| `POSITION_CLIP` | `1e-6` | as in [Evaluation](#evaluation) |
| `HEADLINE_DISTANCES` | `[1, 5, 10, 21, 42, 63, 126]` | as in [Evaluation](#evaluation) |
| `TAIL_SIZES` | `[0.05, 0.1]` | as in [Evaluation](#evaluation) |
| `CONFIDENCE_LEVEL` | `0.95` | as in [Evaluation](#evaluation) |
| `CLOSED_DAYS_SPLIT_UP_TO` | `4` | as in [Evaluation](#evaluation) |
| `MIN_EXPECTED_PER_BUCKET` | `30` | as in [Evaluation](#evaluation) |
| `MAX_BUCKETS` | `20` | as in [Evaluation](#evaluation) |
| `CHART_BUCKETS` | `10` | as in [Evaluation](#evaluation) |
| `RELIABLE_CALENDAR_DAYS` | `180` | as in [Evaluation](#evaluation) |
| `FIGURES` | `False` | `True` also draws every expiry and every block; slow |
| `DATA_DIR` | `data/` | where the quotes and closes are stored |
| `OUTPUT_DIR` | `outputs/` | where results are written |

- Writes under the name `demo` and the root `DEMO`; the [data reference](data_reference.md#demo-files) lists the folders.
- Prints five steps, a table of the largest differences between fitted and true densities by horizon, the scores, the folders, and the values to set in `1_density.ipynb` and `2_accuracy.ipynb`.
- A second run keeps what is stored and takes a few seconds. Other market settings stop the run with the list of folders to remove.

## Data pull

Pulls option and index data from ThetaData and daily index bars from Yahoo Finance.

```
venv/bin/python scripts/pull_data.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `MODE` | `"history"` | the sessions: `"history"` from `START` to `END`; `"update"` from `START` to the latest completed session; `"current"` the latest completed session only |
| `START` | `"2022-01-03"` | first session; not used by `"current"` |
| `END` | `"2026-11-27"` | last session; used by `"history"` only |
| `OPTION_ROOTS` | `["SPXW"]` | option roots of the option entries: `SPXW`, `SPXPM` (until 2017-04-28) and `SPXQ` (until 2014) |
| `INDEX_SYMBOLS` | `["SPX", "VIX"]` | indexes of the `eod` entry |
| `MAX_DTE` | `730` | longest expiry kept, in calendar days; another value needs new entry names |
| `PULLS` | see below | the entries, one per folder |
| `OVERWRITE` | `False` | `True` pulls stored files again |
| `RETRY_EMPTY` | `False` | `True` asks again for past sessions that came back empty |
| `WORKERS` | `4` | requests at the same time, 1 to 8; no more than the subscription allows |
| `DATA_DIR` | `data/` | where the files are stored |

An entry of `PULLS` is a dictionary with five keys:

| Key | Meaning |
| --- | --- |
| `on` | `True` or `False`: whether the entry is pulled |
| `name` | the folder it is stored in |
| `method` | the method of the `thetadata` library, or `yahoo_history` |
| `symbols` | the roots or indexes |
| `args` | the other arguments of the method; the script fills in the symbol and the dates |

The entries as set:

| `name` | `on` | `method` | `symbols` | `args` |
| --- | --- | --- | --- | --- |
| `quote` | `False` | `option_at_time_quote` | `OPTION_ROOTS` | `expiration` `"*"`, `time_of_day` `"close"`, `max_dte` `MAX_DTE` |
| `greeks_eod` | `False` | `option_history_greeks_eod` | `OPTION_ROOTS` | `expiration` `"*"`, `max_dte` `MAX_DTE` |
| `open_interest` | `False` | `option_history_open_interest` | `OPTION_ROOTS` | `expiration` `"*"`, `max_dte` `MAX_DTE` |
| `eod` | `True` | `index_history_eod` | `INDEX_SYMBOLS` | none |
| `bars_5m` | `False` | `index_history_ohlc` | `["SPX"]` | `interval` `"5m"`, `start_time` `"open"`, `end_time` `"close"` |
| `daily` | `False` | `yahoo_history` | `["SPX"]` | `tickers` `{"SPX": "^GSPC"}`, `start` `"1988-01-04"`, `interval` `"1d"`, `auto_adjust` `False`, `actions` `False` |

- The keys are read from a file `.env` in the repository root, which must set both `THETADATA_OPTIONS_API_KEY` and `THETADATA_INDEX_API_KEY`. The Yahoo entry needs no key.
- The times `"open"` and `"close"` follow the trading calendar, early closes included. A time of day can also be written `"HH:MM"`.
- `daily` ignores `MODE`, `START` and `END`: it fetches every bar from its own `start` to the session before the latest completed one. Stored bars must come back unchanged, or the run stops; new bars are added at the end.
- Writes one file per symbol, entry and session under `data/`, and one row per attempt to `data/manifest.csv`.
- Prints one line per file, the totals and an inventory of `data/`.
- Stored files are skipped. An error is tried again on the next run; an empty answer for a past session is not, unless `RETRY_EMPTY` is set.
- ThetaData finishes its end-of-day reports in the early evening, so pull the current session after 17:15 Eastern.

## Quote import

Stores option quotes from your own CSV or Parquet files as the later steps read them.

```
venv/bin/python scripts/import_quotes.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `SOURCE` | `my_data/quotes.csv` | one CSV or Parquet file, or a folder of them |
| `ROOT` | `"SPXW"` | the option root; it must be in the root table of `datapull/roots.py` |
| `TIME_OF_DAY` | `"close"` | when the quotes were taken: `"close"`, `"open"` or `"HH:MM"` Eastern |
| `MAX_DTE` | `730` | longest expiry kept, in calendar days |
| `COLUMNS` | see below | your file's name for each column |
| `CALL_LABEL` | `"C"` | how the file writes a call |
| `PUT_LABEL` | `"P"` | how the file writes a put |
| `STRIKE_DIVISOR` | `1` | strikes are divided by this; 1000 for a file in thousandths |
| `TIMESTAMP_ZONE` | `"America/New_York"` | time zone of quote times that carry none |
| `OVERWRITE` | `False` | `True` replaces stored sessions |
| `DATA_DIR` | `data/` | where the files are stored |

`COLUMNS` as set:

| Key | Value | Meaning |
| --- | --- | --- |
| `date` | `"quote_date"` | the session of the quote |
| `expiration` | `"expiration"` | the expiration |
| `strike` | `"strike"` | the strike |
| `right` | `"right"` | call or put |
| `bid` | `"bid"` | the bid |
| `ask` | `"ask"` | the ask |
| `timestamp` | `None` | the time of the quote; `None` when the file has none |
| `root` | `None` | the option root; `None` when the file holds one root |

- The [data reference](data_reference.md#imported-files) lists the accepted values and the reasons for which a file is refused.
- Writes one file per session under `data/options/<ROOT>/quote/`, and one row per session to `data/manifest.csv`.
- Prints one line per session with the contracts left out by reason, the totals and an inventory of `data/`.
- Stored sessions are skipped.

## Close import

Stores a daily close series from your own CSV or Parquet file, for the evaluation and the benchmark.

```
venv/bin/python scripts/import_closes.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `SOURCE` | `my_data/closes.csv` | one CSV or Parquet file |
| `SYMBOL` | `"SPX"` | the index that the option roots settle on |
| `SERIES_NAME` | `"daily"` | name of the series; the benchmark's `SERIES_NAME` and the evaluation's `CLOSE_SOURCES` use `"daily"` |
| `COLUMNS` | see below | your file's name for the date and for the close |
| `OVERWRITE` | `False` | `True` replaces a stored series |
| `DATA_DIR` | `data/` | where the series is stored |

- As set, `COLUMNS` is `{"date": "date", "close": "close"}`.
- Writes `data/yahoo/<SYMBOL>/<SERIES_NAME>/series.parquet` and one row to `data/manifest.csv`.
- Prints the number of bars and their range, and an inventory of `data/`.
- Stops when the series is already stored, unless `OVERWRITE` is `True`.

## Densities

Fits one density per expiry and trade date.

```
venv/bin/python scripts/run_rnd.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `RUN_NAME` | `"svi_v2"` | name of the density run |
| `ROOTS` | `["SPXW", "SPXPM", "SPXQ"]` | option roots to fit |
| `START` | `"2012-06-01"` | first trade date |
| `END` | `"2026-11-27"` | last trade date |
| `EXPIRATIONS` | `"*"` | `"*"` fits and stores every expiry; a list of dates is a trial that prints its fits and stores none |
| `FIGURES` | `False` | `True` draws every fitted expiry; slow |
| `MIN_BID` | `0.05` | lowest bid used, in index points |
| `MAX_QUOTE_AGE_SECONDS` | `300` | oldest quote used, in seconds before the snapshot |
| `FORWARD_PAIRS` | `10` | put-call pairs nearest the money that set the forward |
| `MIN_POINTS_PER_SIDE` | `5` | fewest puts and fewest calls that a fit needs |
| `SMILE` | `"svi"` | the curve; `"svi"` is the only one |
| `FIT_OBJECTIVE` | `"vol"` | `"vol"` fits volatilities; `"price"` fits prices and does not converge on many expiries |
| `BUTTERFLY_PENALTY` | `1e6` | weight of the penalty on a negative density |
| `OVERWRITE` | `False` | `True` fits stored sessions again |
| `DATA_DIR` | `data/` | where the quotes are read |
| `OUTPUT_DIR` | `outputs/` | where results are written |

- Saves `MIN_BID` to `BUTTERFLY_PENALTY` with the run.
- Writes slices and points under `outputs/rnd/<RUN_NAME>/`, one file of each per root and session.
- Prints one line per root and session with the number of expiries, how many have a density and how many are valid, the sessions with no quote file, and the totals.
- Stored sessions are skipped.

## Close check

Compares the close of each source with the spot implied by the forwards of the same day, before a closes set is chosen.

```
venv/bin/python scripts/check_closes.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `SOURCE_RUN` | `"svi_v2"` | the density run whose forwards are used |
| `ROOTS` | `["SPXW", "SPXPM", "SPXQ"]` | its option roots |
| `INDEX_SYMBOL` | `"SPX"` | the index |
| `START` | `"2012-06-01"` | first session |
| `END` | `"2026-11-27"` | last session |
| `CLOSE_SOURCES` | `("options", "SPXW", "greeks_eod")`, `("index", "SPX", "eod")`, `("yahoo", "SPX", "daily")` | the sources compared, each as asset, symbol and pull |
| `SHOWN_LARGEST` | `15` | how many of the largest deviations are printed per source |
| `DATA_DIR` | `data/` | where the closes are read |
| `OUTPUT_DIR` | `outputs/` | where the densities are read and the table is written |

- Writes one CSV file under `outputs/closes/checks/`, replaced on every run. Nothing else reads it.
- Prints the deviations in basis points per source and year, the largest ones, and the sessions without an implied spot.
- A close that looks wrong is left out by its date in `EXCLUDED_CLOSES` of `scripts/run_evaluation.py`.

## Evaluation

Stores one index close per session, places each outcome in its density, and scores the raw and the lognormal density block by block.

```
venv/bin/python scripts/run_evaluation.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `EVALUATION_NAME` | `"pm_thetadata_yahoo"` | name of the evaluation |
| `SOURCE_RUN` | `"svi_v2"` | the density run to score |
| `ROOTS` | `["SPXW", "SPXPM", "SPXQ"]` | option roots scored together; all must settle at the close |
| `INDEX_SYMBOL` | `"SPX"` | the index whose closes are the outcomes |
| `HISTORY_START` | `"2012-06-01"` | first trade date |
| `HISTORY_END` | `"2026-11-27"` | last trade date; a later one needs no new name |
| `BLOCKS` | trade dates from `2012-06-01`, `2017-01-03`, `2017-05-01` and `2022-01-03`, each to `2026-11-27` | ranges of trade dates that are scored, each on its own |
| `CLOSES_NAME` | `"thetadata_yahoo"` | name of the closes set |
| `CLOSE_SOURCES` | `("options", "SPXW", "greeks_eod")`, `("index", "SPX", "eod")`, `("yahoo", "SPX", "daily")` | sources of the closes, each as asset, symbol and pull; the first one with a close on a session is used |
| `EXCLUDED_CLOSES` | `[]` | sessions whose close is not used |
| `MAX_PARITY_RMSE_OVER_FORWARD` | `0.0025` | largest error of the parity line, as a share of the forward |
| `MAX_RMS_VOL_ERROR_PCT` | `3` | largest root mean squared error of the fit, in volatility points |
| `MAX_ABS_VARIANCE_GAP_PCT` | `15` | largest variance gap, in percent |
| `MIN_DISCOUNT` | `0.9` | smallest discount factor |
| `MIN_SHARE_OK_PER_SESSION` | `0.7` | a trade date with a smaller share of fitted expiries is left out |
| `EXCLUDED_SESSIONS` | `["2026-06-26"]` | trade dates left out by hand |
| `MAX_CALENDAR_DAYS` | `365` | longest expiry scored, in calendar days |
| `POSITION_CLIP` | `1e-6` | positions are kept this far from 0 and 1 for the normal score |
| `HEADLINE_DISTANCES` | `[1, 5, 10, 21, 42, 63, 126]` | horizons of the printed tables and the bucket charts, in trading days |
| `TAIL_SIZES` | `[0.05, 0.1]` | tail sizes of the share measures |
| `CONFIDENCE_LEVEL` | `0.95` | level of every band and range |
| `CLOSED_DAYS_SPLIT_UP_TO` | `4` | longest horizon that is also split by weekends and holidays in the window |
| `MIN_EXPECTED_PER_BUCKET` | `30` | fewest expected rows per bucket of the chi-square test |
| `MAX_BUCKETS` | `20` | most buckets of that test |
| `CHART_BUCKETS` | `10` | buckets of the bucket charts |
| `RELIABLE_CALENDAR_DAYS` | `180` | calendar days beyond which the figures mark the horizons |
| `DATA_DIR` | `data/` | where the closes are read |
| `OUTPUT_DIR` | `outputs/` | where densities are read and results written |
| `FIGURES` | `True` | `True` draws the figures of each block |

- Saves the sources and `EXCLUDED_CLOSES` with the closes set: another choice needs a new `CLOSES_NAME`. Saves `MAX_PARITY_RMSE_OVER_FORWARD` to `POSITION_CLIP`, the roots and the closes set with the rows: another choice needs a new `EVALUATION_NAME`.
- Writes the closes under `outputs/closes/index/<INDEX_SYMBOL>/<CLOSES_NAME>/`, and rows and block results under `outputs/evaluation/<EVALUATION_NAME>/` for the raw density, `<SOURCE_RUN>`, and the lognormal one, `<SOURCE_RUN>_lognormal`.
- Prints the closes by source, the rows by flag, the trade dates left out, and a table of measures for each block and density.
- A stored close is never changed. Rows and block results are made again on every run.

## Beta curve

Fits one beta curve per fit date and horizon, corrects the rows and scores them.

```
venv/bin/python scripts/run_correction.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `EVALUATION_NAME` | `"pm_thetadata_yahoo"` | the evaluation whose rows are read |
| `SOURCE_RUN` | `"svi_v2"` | the density run of that evaluation |
| `HISTORY_START` | `"2012-06-01"` | first trade date |
| `HISTORY_END` | `"2026-11-27"` | last trade date; a later one needs no new name |
| `CORRECTION_NAME` | `"beta_v1"` | name of the correction |
| `METHOD` | `"beta"` | the curve; `"beta"` is the only one |
| `TRAINING_SAMPLE` | `"strict"` | rows that train a curve: `"strict"` or `"extended"` |
| `REFIT` | `"monthly"` | `"monthly"` fits on the first session of each month; `"once"` only on `FIRST_FIT_DATE` |
| `FIRST_FIT_DATE` | `"2017-05-01"` | first fit date; earlier rows are not corrected |
| `MAX_DISTANCE` | `252` | longest horizon with a curve |
| `POOL_FROM_DISTANCE` | `21` | beyond this horizon, nearby horizons train the curve too |
| `POOL_SHARE` | `0.1` | how far those reach on each side, as a share of the horizon |
| `MIN_TRAINING_WINDOWS` | `8` | fewest windows, one after the other, that the training rows must span |
| `MIN_TRAINING_ROWS` | `50` | fewest training rows |
| `BLOCKS` | trade dates from `2017-05-01` and `2022-01-03`, each to `2026-11-27` | ranges of trade dates that are scored, each on its own; the evaluation must hold the same blocks |
| `FIGURES` | `True` | `True` draws the figures of each block |
| `OUTPUT_DIR` | `outputs/` | where results are read and written |

- Saves every setting above except `HISTORY_END`, `BLOCKS`, `FIGURES` and `OUTPUT_DIR` with the curves and the rows.
- Writes curves, rows and block results under `outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<CORRECTION_NAME>/`.
- Prints the curves by status, the rows by reason, and for each block the measures before and after with the gain.
- Everything is made again on every run.

## Calendar regression

Fits the shift and the stretch of the normal score by regression once per fit date, corrects the rows and scores them.

```
venv/bin/python scripts/run_state_correction.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `EVALUATION_NAME` | `"pm_thetadata_yahoo"` | the evaluation whose rows are read |
| `SOURCE_RUN` | `"svi_v2"` | the density run of that evaluation |
| `HISTORY_START` | `"2012-06-01"` | first trade date |
| `HISTORY_END` | `"2026-11-27"` | last trade date; a later one needs no new name |
| `CORRECTION_NAME` | `"calendar_v1"` | name of the correction |
| `CENTRE_VARIABLES` | `[]` | variables of the shift, next to its constant: any of `log_distance`, `closed`, `skew`, `vol`, `move` |
| `WIDTH_VARIABLES` | `["log_distance", "closed"]` | variables of the stretch, next to its level: any of the same five |
| `TRAINING_SAMPLE` | `"strict"` | rows that train a fit: `"strict"` or `"extended"` |
| `REFIT` | `"monthly"` | `"monthly"` fits on the first session of each month; `"once"` only on `FIRST_FIT_DATE` |
| `FIRST_FIT_DATE` | `"2016-05-02"` | first fit date |
| `WARM_UP_FITS` | `12` | this many first fits are stored and not used |
| `MIN_TRAINING_ROWS` | `50` | fewest training rows |
| `VOL_REFERENCE_DISTANCE` | `21` | horizon of the expiry that gives `vol` |
| `MOVE_SESSIONS` | `5` | sessions over which `move` is measured |
| `SESSIONS_PER_YEAR` | `252` | trading days in a year, the unit of the shift |
| `BLOCKS` | trade dates from `2017-05-01` and `2022-01-03`, each to `2026-11-27` | ranges of trade dates that are scored, each on its own; the evaluation must hold the same blocks |
| `COMPARE_WITH` | `["beta_v1"]` | stored corrections that this one is also compared with |
| `FIGURES` | `True` | `True` draws the figures of each block |
| `OUTPUT_DIR` | `outputs/` | where results are read and written |

- With 12 fits of warm-up the first fit in use is that of 2017-05-01, as for the other corrections.
- Saves every setting above except `HISTORY_END`, `BLOCKS`, `COMPARE_WITH`, `FIGURES` and `OUTPUT_DIR` with its tables; `COMPARE_WITH` is saved with each block.
- Writes state, fits, params, rows and block results under `outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<CORRECTION_NAME>/`.
- Prints the fits by status with the coefficients of the first and the last one, the rows by reason, and a table for each block.
- Everything is made again on every run.

## Tilts

Applies the power tilt or the Sharpe shift with a price of risk that is fixed or estimated, and scores the corrected rows.

```
venv/bin/python scripts/run_tilt_correction.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `EVALUATION_NAME` | `"pm_thetadata_yahoo"` | the evaluation whose rows are read |
| `SOURCE_RUN` | `"svi_v2"` | the density run of that evaluation |
| `HISTORY_START` | `"2012-06-01"` | first trade date |
| `HISTORY_END` | `"2026-11-27"` | last trade date; a later one needs no new name |
| `CORRECTION_NAME` | `"power_v1"` | name of the correction |
| `METHOD` | `"power"` | `"power"`, the power tilt, or `"sharpe"`, the Sharpe shift |
| `PRICE_OF_RISK` | `"learned"` | `"learned"` estimates it on each fit date; a number holds it fixed: a risk aversion, or a Sharpe ratio a year |
| `REFIT` | `"monthly"` | `"monthly"` or `"once"`; a fixed price needs `"once"` |
| `FIRST_FIT_DATE` | `"2017-05-01"` | first fit date; earlier rows are not corrected |
| `TRAINING_SAMPLE` | `"strict"` | estimated only: rows that train a fit, `"strict"` or `"extended"` |
| `MIN_TRAINING_ROWS` | `50` | estimated only: fewest training rows |
| `CAP` | `"last_quote"` | power tilt only: where the weight stops rising; `"last_quote"` is the highest used strike, a number between 0.5 and 1 is that quantile of the raw density |
| `SEARCH_LIMIT` | `15.0` | power tilt, estimated only: largest risk aversion searched |
| `SEARCH_STEP` | `0.05` | power tilt, estimated only: step of the search |
| `SESSIONS_PER_YEAR` | `252` | Sharpe shift only: trading days in a year |
| `BLOCKS` | trade dates from `2017-05-01` and `2022-01-03`, each to `2026-11-27` | ranges of trade dates that are scored, each on its own; the evaluation must hold the same blocks |
| `COMPARE_WITH` | `["beta_v1", "calendar_v1"]` | stored corrections that this one is also compared with |
| `FIGURES` | `True` | `True` draws the figures of each block |
| `OUTPUT_DIR` | `outputs/` | where results are read and written |

- Saves the settings that the chosen method uses with its tables; `COMPARE_WITH` is saved with each block.
- Writes fits, params, rows and block results under `outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<CORRECTION_NAME>/`.
- Prints the fits by status with the range of the price of risk, the rows by reason, and a table for each block.
- Everything is made again on every run.

## Benchmark

Fits a GJR-GARCH model to daily closes once per fit date, simulates each trade date's density from past shocks, and scores it on the rows of the evaluation.

```
venv/bin/python scripts/run_garch.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `RUN_NAME` | `"gjr_fhs_v1"` | name of the benchmark run |
| `EVALUATION_NAME` | `"pm_thetadata_yahoo"` | the evaluation whose rows are read |
| `SOURCE_RUN` | `"svi_v2"` | the density run of that evaluation |
| `HISTORY_START` | `"2012-06-01"` | first trade date |
| `HISTORY_END` | `"2026-11-27"` | last trade date; a later one needs no new name |
| `BLOCKS` | trade dates from `2012-06-01`, `2017-01-03`, `2017-05-01` and `2022-01-03`, each to `2026-11-27` | ranges of trade dates that are scored, each on its own; the evaluation must hold the same blocks; an empty list scores none |
| `COMPARE_WITH` | `["beta_v1", "calendar_v1", "power_v1", "sharpe_v1", "power_g1", "power_g2", "power_g4"]` | stored corrections that the benchmark is also compared with; an empty list for none |
| `SERIES_SYMBOL` | `"SPX"` | index of the close series under `data/yahoo/` |
| `SERIES_NAME` | `"daily"` | name of that series |
| `FIRST_CLOSE` | `"1988-01-04"` | first close used; the series needs a bar on every session from here on |
| `WINDOW_SESSIONS` | `None` | `None` fits to all returns since `FIRST_CLOSE`; a number, to the latest that many |
| `REFIT` | `"monthly"` | `"monthly"` fits on the first session of each month; `"once"` only on `FIRST_FIT_DATE` |
| `FIRST_FIT_DATE` | `"2012-06-01"` | first fit date; earlier trade dates get no value |
| `SHOCKS` | `"historical"` | `"historical"` draws past shocks; `"normal"` draws normal ones |
| `PATHS` | `100_000` | simulated paths per trade date |
| `SEED` | `1988` | seed of the paths |
| `DENSITY_GRID_STEP` | `0.05` | step of the grid for the density of the shocks, in bandwidths |
| `WORKERS` | `4` | trade dates computed at the same time; results do not depend on it |
| `OVERWRITE` | `False` | `True` computes stored trade dates again |
| `FIGURES` | `True` | `True` draws the figures of each block |
| `DATA_DIR` | `data/` | where the closes are read |
| `OUTPUT_DIR` | `outputs/` | where results are read and written |

- Saves `SERIES_SYMBOL` to `DENSITY_GRID_STEP` with the model. The history range is not saved, so a longer one keeps the name.
- Writes fits and daily states under `outputs/garch/<RUN_NAME>/`, and rows and block results under `outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<RUN_NAME>/`.
- Prints the largest difference between its closes and those of the evaluation, the rows by reason, its progress with the time left, and a table for each block.
- Stored trade dates are skipped. A trade date is complete when its rows file exists.

## Pooled gains

Averages log score differences between densities over ranges of horizons, with bands from a block bootstrap over trade dates.

```
venv/bin/python scripts/run_pooled.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `EVALUATION_NAME` | `"pm_thetadata_yahoo"` | the evaluation whose rows are read |
| `SOURCE_RUN` | `"svi_v2"` | the density run of that evaluation |
| `STUDY_NAME` | `"pooled_v1"` | name of the study |
| `CORRECTIONS` | `["beta_v1", "calendar_v1", "power_v1", "sharpe_v1", "power_g1", "power_g2", "power_g4"]` | stored corrections to include |
| `BENCHMARKS` | `["gjr_fhs_v1"]` | stored benchmark runs; at least one |
| `SAMPLE` | `"strict"` | rows used: `"strict"` or `"extended"` |
| `DISTANCE_BUCKETS` | `(1, 5)`, `(6, 21)`, `(22, 63)`, `(64, 126)` | ranges of horizons, rising and without overlap; all of them together form one more |
| `BLOCKS` | trade dates from `2012-06-01` and `2017-05-01`, each to `2026-11-27` | ranges of trade dates that are scored, each on its own; the evaluation must hold the same blocks |
| `BLOCK_SESSIONS` | `252` | trade dates in one block of the bootstrap |
| `DRAWS` | `2000` | bootstrap draws |
| `SEED` | `20261209` | seed of the draws |
| `MIX_STEP` | `0.01` | step of the weights searched for the best mix of two densities |
| `OUTPUT_DIR` | `outputs/` | where results are read and written |

- Saves every setting except `OUTPUT_DIR` with each block.
- Writes `pooled_gain.csv` and `mix_weight.csv` for each block under `outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<STUDY_NAME>/`.
- Prints one line per pair of densities with the difference, its band and the share of rows won, and one line per mix.
- Everything is made again on every run.

## Price of risk

Finds the price of risk that fits the outcomes best in each group of rows, and compares implied and realized premium and variance.

```
venv/bin/python scripts/run_risk_price.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `EVALUATION_NAME` | `"pm_thetadata_yahoo"` | the evaluation whose rows are read |
| `SOURCE_RUN` | `"svi_v2"` | the density run of that evaluation |
| `STUDY_NAME` | `"risk_price_v1"` | name of the study |
| `POWER_RUNS` | `["power_g1", "power_g2", "power_g4", "power_v1"]` | stored power tilts to compare |
| `SAMPLE` | `"strict"` | rows used: `"strict"` or `"extended"` |
| `CAP` | `"last_quote"` | cap of the power tilt, as in [Tilts](#tilts) |
| `SEARCH_LIMIT` | `15.0` | largest risk aversion searched |
| `SEARCH_STEP` | `0.05` | step of that search |
| `SESSIONS_PER_YEAR` | `252` | trading days in a year |
| `SHARPE_LIMIT` | `1.5` | largest Sharpe ratio of the gain curve |
| `SHARPE_STEP` | `0.05` | step of that curve |
| `CORE_DISTANCES` | `[1, 5, 10, 21, 42, 63, 126]` | horizons that each form a group |
| `DISTANCE_BUCKETS` | `(1, 5)`, `(6, 21)`, `(22, 63)`, `(64, 126)`, `(127, 252)` | ranges of horizons that each form a group; the group `all` covers all of them |
| `VOL_REFERENCE_DISTANCE` | `21` | a trade date's volatility is that of its expiry nearest this horizon |
| `VOL_GROUPS` | `3` | number of equal groups of trade dates by that volatility |
| `BLOCKS` | trade dates from `2012-06-01` and `2017-05-01`, each to `2026-11-27` | ranges of trade dates that are scored, each on its own; the evaluation must hold the same blocks |
| `BLOCK_SESSIONS` | `252` | trade dates in one block of the bootstrap |
| `DRAWS` | `2000` | bootstrap draws |
| `SEED` | `20261209` | seed of the draws |
| `OUTPUT_DIR` | `outputs/` | where results are read and written |

- Saves every setting except `OUTPUT_DIR` with each block.
- Writes `price_of_risk.csv`, `premium.csv`, `variance_ratio.csv` and `gain_by_price.csv` for each block under `outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<STUDY_NAME>/`.
- Prints the price of risk of each group with its bands, and the premium and the variance ratio of each density.
- Everything is made again on every run.

## Large index moves

Compares the probability that each density gave to a close at or below five levels with how often it happened.

```
venv/bin/python scripts/run_events.py
```

| Setting | Value | Meaning |
| --- | --- | --- |
| `EVALUATION_NAME` | `"pm_thetadata_yahoo"` | the evaluation whose rows are read |
| `SOURCE_RUN` | `"svi_v2"` | the density run of that evaluation |
| `HISTORY_START` | `"2012-06-01"` | first trade date of the benchmark's probabilities |
| `HISTORY_END` | `"2026-11-27"` | last trade date of them |
| `STUDY_NAME` | `"events_v1"` | name of the study |
| `LEVELS` | `[-2, -1, 0, 1, 2]` | the levels, in at-the-money standard deviations around the forward |
| `CORRECTIONS` | `["beta_v1", "calendar_v1", "power_v1", "sharpe_v1", "power_g1", "power_g2", "power_g4"]` | stored corrections to include |
| `BENCHMARKS` | `["gjr_fhs_v1"]` | stored benchmark runs; at least one |
| `BLOCKS` | trade dates from `2012-06-01` and `2017-05-01`, each to `2026-11-27` | ranges of trade dates that are scored, each on its own; the evaluation must hold the same blocks |
| `WORKERS` | `4` | trade dates computed at the same time; results do not depend on it |
| `OVERWRITE` | `False` | `True` computes stored probabilities again |
| `DATA_DIR` | `data/` | where the closes of the benchmark are read |
| `OUTPUT_DIR` | `outputs/` | where results are read and written |

- Saves `EVALUATION_NAME`, `SOURCE_RUN` and `LEVELS` with the benchmark's probabilities, and every setting except `WORKERS`, `OVERWRITE`, `DATA_DIR` and `OUTPUT_DIR` with each block.
- Writes the benchmark's probabilities, one file per trade date, and `events.csv` for each block under `outputs/evaluation/<EVALUATION_NAME>/<SOURCE_RUN>_<STUDY_NAME>/`.
- Prints its progress, and for each block what happened and what each density priced at 5, 21 and 63 trading days.
- Stored trade dates of the benchmark are skipped; `events.csv` is made again on every run.

## Runs of the paper

### Pulls

The pull script as set does not make these. Set `MODE` to `"history"`, turn on the entries of one line, turn off the others, and run the script once per line:

| Entries on | `START` | `END` | Symbols |
| --- | --- | --- | --- |
| `quote` | `"2012-06-01"` | `"2026-11-27"` | `OPTION_ROOTS = ["SPXW"]` |
| `quote` | `"2012-06-01"` | `"2017-04-28"` | `OPTION_ROOTS = ["SPXPM", "SPXQ"]` |
| `greeks_eod` | `"2017-01-03"` | `"2026-11-27"` | `OPTION_ROOTS = ["SPXW"]` |
| `eod`, `daily` | `"2022-01-03"` | `"2026-11-27"` | `INDEX_SYMBOLS = ["SPX"]` |

- `quote` gives the densities.
- `greeks_eod`, `eod` and `daily` give the closes, in that order of priority: 2,488 closes, 1 close and 1,155 closes of the 3,644 in the set `thetadata_yahoo`.
- `daily` also gives the returns since 1988 for the benchmark.
- `greeks_eod` came back empty for every date tried before 2017-01-03. On a Standard index subscription, `eod` was refused for 2017-01-03 and answered for 2022-01-03.
- `open_interest`, `bars_5m` and the index `VIX` are not needed.

### Order and settings

Run these from top to bottom; each run reads the results of the ones above it. With "none", the script as set makes the run.

| Run | Script | Settings that differ from the script |
| --- | --- | --- |
| `svi_v2` | `scripts/run_rnd.py` | none |
| `pm_thetadata_yahoo` | `scripts/run_evaluation.py` | none |
| `beta_v1` | `scripts/run_correction.py` | none |
| `calendar_v1` | `scripts/run_state_correction.py` | none |
| `power_v1` | `scripts/run_tilt_correction.py` | none |
| `sharpe_v1` | `scripts/run_tilt_correction.py` | `CORRECTION_NAME = "sharpe_v1"`, `METHOD = "sharpe"`, `COMPARE_WITH = ["beta_v1", "calendar_v1", "power_v1"]` |
| `power_g1` | `scripts/run_tilt_correction.py` | `CORRECTION_NAME = "power_g1"`, `PRICE_OF_RISK = 1.0`, `REFIT = "once"`, `FIRST_FIT_DATE = "2012-06-01"`, `COMPARE_WITH = []`, `BLOCKS` with the four ranges below |
| `power_g2` | `scripts/run_tilt_correction.py` | `CORRECTION_NAME = "power_g2"`, `PRICE_OF_RISK = 2.0`, `REFIT = "once"`, `FIRST_FIT_DATE = "2012-06-01"`, `COMPARE_WITH = []`, `BLOCKS` with the four ranges below |
| `power_g4` | `scripts/run_tilt_correction.py` | `CORRECTION_NAME = "power_g4"`, `PRICE_OF_RISK = 4.0`, `REFIT = "once"`, `FIRST_FIT_DATE = "2012-06-01"`, `COMPARE_WITH = []`, `BLOCKS` with the four ranges below |
| `gjr_fhs_v1` | `scripts/run_garch.py` | none |
| `pooled_v1` | `scripts/run_pooled.py` | none |
| `risk_price_v1` | `scripts/run_risk_price.py` | none |
| `events_v1` | `scripts/run_events.py` | none |
| `power_q999` | `scripts/run_tilt_correction.py` | `CORRECTION_NAME = "power_q999"`, `CAP = 0.999`, `COMPARE_WITH = ["power_v1"]` |
| `pm_thetadata` | `scripts/run_evaluation.py` | `EVALUATION_NAME = "pm_thetadata"`, `CLOSES_NAME = "thetadata"`, `CLOSE_SOURCES` without the Yahoo line, `HISTORY_START = "2017-01-03"`, `BLOCKS` without the range from 2012-06-01 |
| `pm_yahoo` | `scripts/run_evaluation.py` | `EVALUATION_NAME = "pm_yahoo"`, `CLOSES_NAME = "yahoo"`, `CLOSE_SOURCES = [("yahoo", "SPX", "daily")]` |

- The `BLOCKS` of the three fixed tilts are `("2012-06-01", "2026-11-27")`, `("2017-01-03", "2026-11-27")`, `("2017-05-01", "2026-11-27")`, `("2022-01-03", "2026-11-27")`.
- The run of `scripts/run_evaluation.py` also makes the lognormal density, `svi_v2_lognormal`, that the paper compares in its section on robustness.
- `scripts/check_closes.py` can run once `svi_v2` is stored. It changes no result.
- The last three runs are for robustness only, and no other run reads them.
- Run times on one computer, where one was noted: `svi_v2` 37 minutes for 754 sessions of `SPXW`; `power_v1` 115 s; `sharpe_v1` 39 s; the three fixed tilts 51 to 55 s each; `power_q999` 99 s; `gjr_fhs_v1` 8 minutes for 1,231 trade dates with 4 workers; `pooled_v1` about 3 minutes; `risk_price_v1` 16 minutes; `events_v1` 56 minutes with 4 workers.

### Numbers that no stored run holds

Three sets of numbers in the paper come from the same functions with other settings. All use the block from 2017-05-01, so set `BLOCKS = [("2017-05-01", "2026-11-27")]` in each run below.

Bands at single horizons, in the table of log score differences and the figure of the lead over the benchmark: `scripts/run_pooled.py` with

```python
STUDY_NAME = "pooled_days"
DISTANCE_BUCKETS = [(day, day) for day in range(1, 127)]
```

Bands with blocks of 126 and 504 trade dates: `scripts/run_pooled.py` with one new name per run. For the single horizons, set `DISTANCE_BUCKETS` as above too.

| Bands | `STUDY_NAME` | `BLOCK_SESSIONS` | `DISTANCE_BUCKETS` |
| --- | --- | --- | --- |
| ranges of horizons, blocks of 126 | `"pooled_block126"` | `126` | as set |
| ranges of horizons, blocks of 504 | `"pooled_block504"` | `504` | as set |
| single horizons, blocks of 126 | `"pooled_days_block126"` | `126` | single days |
| single horizons, blocks of 504 | `"pooled_days_block504"` | `504` | single days |

The column over all horizons of the price of risk table pools horizons 1 to 126, while `risk_price_v1` pools 1 to 252. `scripts/run_risk_price.py` gives it in the group `all` with

```python
STUDY_NAME = "risk_price_126"
DISTANCE_BUCKETS = [(1, 5), (6, 21), (22, 63), (64, 126)]
```

The panel by volatility also pools horizons 1 to 126, but no setting gives it: the script forms its volatility groups from every stored horizon. The panel comes from `volatility_groups` in `study/risk_price.py`, applied to the observations at horizons 1 to 126, with three groups of trade dates by the volatility at 21 trading days.
