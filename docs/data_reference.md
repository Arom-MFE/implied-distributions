# Data reference

Every table that the scripts store: where it lies, its columns, its status and reason values, and a short example that loads it. The settings that make each table are in the [configuration](configuration.md).

## Contents

- [Conventions](#conventions)
- [Folder structure](#folder-structure)
- [Input files](#input-files)
- [Imported files](#imported-files)
- [Density tables](#density-tables)
- [Index closes](#index-closes)
- [Row tables](#row-tables)
- [Block results](#block-results)
- [Beta curve tables](#beta-curve-tables)
- [Calendar regression tables](#calendar-regression-tables)
- [Tilt tables](#tilt-tables)
- [Status and reason values](#status-and-reason-values)
- [Benchmark tables](#benchmark-tables)
- [Study tables](#study-tables)
- [Demo files](#demo-files)
- [Known points in the data](#known-points-in-the-data)

## Conventions

The column tables use these types. A blank unit means that the column has none.

| Type | In Parquet files | In CSV files |
| --- | --- | --- |
| text | string | text |
| int, float | 64 bits | number |
| bool | boolean | `True` or `False` |
| date | date | `YYYY-MM-DD` |
| timestamp | microseconds, America/New_York | not used, except `pulled_at_utc` |

- A value that does not exist is missing: null in Parquet, an empty cell in CSV.
- A session is a trading day of the New York Stock Exchange. The horizon of an expiry is its number of sessions to settlement; the tables call it `sessions_to_expiry` or `distance`.
- An expiry is identified by `root` and `expiration` together.
- The examples run from the repository root with the project environment. Except in [Imported files](#imported-files), they read the runs of the paper.

## Folder structure

`data/` holds the input and `outputs/` everything derived from it. Both are built by the scripts and are not in the repository.

| Placeholder | Meaning |
| --- | --- |
| &lt;asset&gt; | `options`, `index` or `yahoo` |
| &lt;symbol&gt; | an option root such as `SPXW`, or an index such as `SPX` |
| &lt;name&gt; | the name of a pull entry, such as `quote` |
| &lt;run&gt; | the density run, such as `svi_v2`: `RUN_NAME` in `scripts/run_rnd.py`, `SOURCE_RUN` in later scripts |
| &lt;closes&gt; | the closes set, such as `thetadata_yahoo` |
| &lt;evaluation&gt; | the evaluation, such as `pm_thetadata_yahoo` |
| &lt;roots&gt; | the evaluation's roots joined with underscores, such as `SPXW_SPXPM_SPXQ` |
| &lt;correction&gt; | the correction, such as `power_v1` |
| &lt;benchmark&gt; | the benchmark run, such as `gjr_fhs_v1` |
| &lt;study&gt; | the study, such as `pooled_v1` |
| &lt;date&gt; | one session or fit date, `YYYY-MM-DD`; its files lie in a folder per year, &lt;YYYY&gt; |
| &lt;start&gt;_&lt;end&gt; | the first and last trade date of a block |

```
data/
  <asset>/<symbol>/<name>/<YYYY>/<date>.parquet    one symbol, one pull, one session
  yahoo/<symbol>/<name>/series.parquet             one series of daily bars
  manifest.csv                                     one row per pull or import

outputs/
  rnd/<run>/
    options/<root>/slices/<YYYY>/<date>.parquet    one row per expiry
    options/<root>/points/<YYYY>/<date>.parquet    one row per out-of-the-money quote
    figures/<root>/<date>/<expiration>.png         with FIGURES set
  rnd_trials/<run>/<root>/<date>/<expiration>.png  figures of a trial
  closes/
    index/<symbol>/<closes>/<YYYY>/<date>.parquet  one index close
    checks/<symbol>_<run>_<roots>.csv              the close check
  evaluation/<evaluation>/
    <run>/                                         the raw density
    <run>_lognormal/                               the lognormal density
    <run>_<correction>/                            a corrected density
    <run>_<benchmark>/                             the benchmark density
    <run>_<study>/                                 a study
  garch/<benchmark>/index/<symbol>/
    fits/<YYYY>/<date>.parquet                     one fit date
    daily/<YYYY>/<date>.parquet                    the model state of one trade date
  demo/                                            the demo's own files
```

Each density folder under an evaluation holds its tables under `options/<roots>/`, one file per trade date or fit date, and its scores under `results/<start>_<end>/`:

| Folder | Raw and lognormal | Beta curve | Calendar regression | Tilts | Benchmark |
| --- | --- | --- | --- | --- | --- |
| `rows/` | yes | yes | yes | yes | yes |
| `curves/` | no | yes | no | no | no |
| `state/` | no | no | yes | no | no |
| `fits/` | no | no | yes | yes | no |
| `params/` | no | no | yes | yes | no |
| `results/` | yes | yes | yes | yes | yes |

Next to every group of tables lies a file `_spec.json` with the settings that made it. A run whose settings differ from it stops.

## Input files

`scripts/pull_data.py` writes these files, one per symbol, pull and session.

| Folder | Library method | Contents |
| --- | --- | --- |
| `data/options/<root>/quote` | `option_at_time_quote` | the last quote of every contract at or before the session close |
| `data/options/<root>/greeks_eod` | `option_history_greeks_eod` | the end-of-day report with prices, volume and ThetaData's own model values |
| `data/index/<symbol>/eod` | `index_history_eod` | the end-of-day report of the index |
| `data/yahoo/<symbol>/daily` | `yahoo_history` | all daily bars from Yahoo Finance in one file |

Two more entries of the script are not used by any later step. `open_interest` holds the stamp columns, `symbol`, `expiration`, `strike`, `right`, `timestamp` and `open_interest`; `bars_5m` holds the stamp columns, `timestamp`, `open`, `high`, `low`, `close`, `volume`, `count` and `vwap`.

Our own columns come first in each file. The vendor's columns follow as returned, except that ThetaData's model values get the ending `_th`.

An option file holds the live contracts of the session. A contract is left out when its expiration lies more than `MAX_DTE` calendar days ahead, when its expiration is not a session, or when it settles at or before the snapshot. An expiration dated on a Saturday, the standard for monthly options until February 2015, settles on the last session before it.

### Option quotes

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `root` | text |  | the option root |
| `settle` | text |  | when the root settles, `PM` for every root used here |
| `asof_date` | date |  | the session |
| `asof_time_et` | text |  | the snapshot time, `HH:MM` Eastern |
| `symbol` | text |  | the root as ThetaData returns it |
| `expiration` | text |  | the expiration as listed, `YYYY-MM-DD` |
| `strike` | float | index points | the strike |
| `right` | text |  | `CALL` or `PUT` |
| `timestamp` | timestamp |  | the time of the quote |
| `bid`, `ask` | float | index points | the best bid and the best ask |
| `bid_size`, `ask_size` | int | contracts | the size at the bid and at the ask |
| `bid_exchange`, `ask_exchange` | int |  | ThetaData's code of the exchange |
| `bid_condition`, `ask_condition` | int |  | ThetaData's code of the quote condition |

### End-of-day option report

`greeks_eod` holds all columns of the quote file, with the closing quote in place of the snapshot, and these.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `open`, `high`, `low`, `close` | float | index points | the day's traded prices of the contract |
| `volume` | int | contracts | the day's volume |
| `count` | int | trades | the number of trades |
| `implied_vol_th` | float | 1 is 100 percent a year | ThetaData's implied volatility |
| `iv_error_th` | float |  | ThetaData's error of that implied volatility |
| `delta_th`, `theta_th`, `vega_th`, `rho_th`, `epsilon_th`, `lambda_th`, `gamma_th`, `vanna_th`, `charm_th`, `vomma_th`, `veta_th`, `vera_th`, `speed_th`, `zomma_th`, `color_th`, `ultima_th` | float | as ThetaData defines them | the greeks of its model |
| `d1_th`, `d2_th`, `dual_delta_th`, `dual_gamma_th` | float | as ThetaData defines them | other terms of its model |
| `underlying_price_th` | float | index points | the index level ThetaData used; the closes sets read it |
| `underlying_timestamp_th` | timestamp |  | the time of that level |

### End-of-day index report

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `symbol` | text |  | the index |
| `asof_date` | date |  | the session |
| `asof_time_et` | text |  | the session close, `HH:MM` Eastern |
| `created` | timestamp |  | when ThetaData made the report |
| `last_trade` | timestamp |  | the time of the last level |
| `open`, `high`, `low`, `close` | float | index points | the day's levels; the closes sets read `close` |
| `volume`, `count`, `bid_size`, `bid_exchange`, `bid_condition`, `ask_size`, `ask_exchange`, `ask_condition` | int |  | fields of the vendor's report that are 0 for an index |
| `bid`, `ask` | float |  | also 0 for an index |

### Yahoo series

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `symbol` | text |  | the index, by our name |
| `ticker` | text |  | the Yahoo ticker, `^GSPC` for SPX |
| `asof_date` | date |  | the session of the bar |
| `Open`, `High`, `Low`, `Close` | float | index points | the day's levels, not adjusted |
| `Adj Close` | float | index points | Yahoo's adjusted close; equal to `Close` for an index |
| `Volume` | int | shares | Yahoo's volume |

### Manifest

`data/manifest.csv` gets one row per attempt to pull or import a file.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `asset`, `symbol`, `name` | text |  | the folder of the file |
| `date` | date |  | the session; for a series, its newest bar |
| `mode` | text |  | the `MODE` of the pull, `series` for a Yahoo series, or `import` |
| `status` | text |  | `ok`; `empty` when the vendor returned nothing or no contract was left; `error` |
| `rows` | int | rows | the rows stored; for a Yahoo series, the bars added |
| `expiries` | int | expiries | the expirations stored; option files only |
| `file` | text |  | the file, relative to `data/` |
| `pulled_at_utc` | timestamp |  | when the attempt was made, in UTC |
| `seconds` | float | seconds | the time it took |
| `message` | text |  | the rows left out by reason, or the error |

### Loading input files

```python
from pathlib import Path
from datapull import storage

data = Path("data")
quotes = storage.load(data, "options", "SPXW", "quote", "2025-11-20", "2025-11-28",
                      columns=["asof_date", "expiration", "strike", "right", "bid", "ask"],
                      filters=[("expiration", "==", "2025-12-19")])
bars = storage.load_series(data, "SPX", "daily", "2017-05-01", "2026-11-27", columns=["asof_date", "Close"])
```

`storage.load` returns the stored sessions in date order and prints how many sessions of the range have no file. Here `quotes` holds the contracts of one expiration on six sessions.

## Imported files

`scripts/import_quotes.py` and `scripts/import_closes.py` read your own CSV or Parquet files and store them in the folders the later steps read. `COLUMNS` in each script gives the name that your file uses for each column.

### Quote file

One row per contract and session, in one file or in a folder of files. All rows of a session must be in the same file.

| `COLUMNS` key | Needed | Accepted values |
| --- | --- | --- |
| `date` | yes | the session: a date, `YYYY-MM-DD` or `YYYYMMDD` |
| `expiration` | yes | the expiration, in the same forms |
| `strike` | yes | a number above 0 once divided by `STRIKE_DIVISOR` |
| `right` | yes | `CALL_LABEL` or `PUT_LABEL` |
| `bid`, `ask` | yes | numbers in index points; an empty cell is a side with no quote |
| `timestamp` | no | the time of the quote: a timestamp, or text `YYYY-MM-DD HH:MM:SS` with or without an offset from UTC |
| `root` | no | the option root; rows of other roots are left out and counted |

A file is refused as a whole, with a list of its problems, when:

- a value cannot be read, or a needed cell other than a bid or an ask is empty;
- a date is not a session, or `TIME_OF_DAY` lies outside the hours of a session;
- a contract appears more than once on a session;
- a session has rows in more than one file.

The stored file is `data/options/<ROOT>/quote/<YYYY>/<date>.parquet` with ten columns of the pulled quote file: `root`, `settle`, `asof_date`, `asof_time_et`, `expiration`, `strike`, `right`, `timestamp`, `bid` and `ask`. The contract rules of a pulled file apply too.

When the file has no quote times, each quote takes the snapshot time, so none counts as stale.

### Close file

One row per session, in one file.

| `COLUMNS` key | Needed | Accepted values |
| --- | --- | --- |
| `date` | yes | the session: a date, `YYYY-MM-DD` or `YYYYMMDD` |
| `close` | yes | the closing level, a number above 0 |

Every session between the first and the last row must be there once, and no other day. The stored file is `data/yahoo/<SYMBOL>/<SERIES_NAME>/series.parquet` with the columns `symbol`, `asof_date` and `Close`. The folder is named after Yahoo because the later steps read every close series there.

### Example

This example imports two contracts into a temporary folder and prints them as stored.

```python
import tempfile
from pathlib import Path
import pandas as pd
from datapull import storage
from ingest import option_quotes

folder = Path(tempfile.mkdtemp())
pd.DataFrame({"quote_date": "2024-06-03", "expiration": "2024-06-21", "strike": [5300, 5300], "right": ["C", "P"],
              "bid": [47.1, 48.9], "ask": [47.6, 49.4]}).to_csv(folder / "quotes.csv", index=False)
columns = {"date": "quote_date", "expiration": "expiration", "strike": "strike", "right": "right", "bid": "bid",
           "ask": "ask", "timestamp": None, "root": None}
option_quotes.run(data_dir=folder / "data", source=folder / "quotes.csv", root="SPXW", time_of_day="close",
                  max_dte=730, columns=columns, call_label="C", put_label="P", strike_divisor=1,
                  timestamp_zone="America/New_York", overwrite=False)
print(storage.load(folder / "data", "options", "SPXW", "quote", "2024-06-03", "2024-06-03"))
```

## Density tables

`scripts/run_rnd.py` writes one slices file and one points file per root and session. The slices row of an expiry holds the parameters of its density, and the density is rebuilt from them.

### Slices

One row per expiry of the session.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `root`, `settle`, `asof_time_et`, `expiration` | text |  | as in the quote file |
| `asof_date` | date |  | the trade date |
| `tau_years` | float | years | time from the snapshot to settlement |
| `calendar_days` | int | days | calendar days from the trade date to settlement |
| `forward` | float | index points | the forward $F$, from put-call parity |
| `discount` | float |  | the discount factor $D$, from put-call parity |
| `parity_pairs` | int | strikes | strikes at which both the call and the put can be used |
| `parity_rmse` | float | index points | root mean squared error of the parity line |
| `quotes_otm` | int | quotes | out-of-the-money quotes |
| `points_used`, `puts_used`, `calls_used` | int | quotes | those used in the fit, in total and by side |
| `k_min`, `k_max` | float |  | lowest and highest $k = \ln(K/F)$ of the used quotes |
| `smile` | text |  | the curve, `svi` |
| `fit_objective` | text |  | what the fit minimizes errors of, `vol` or `price` |
| `a`, `b`, `rho`, `m`, `s` | float |  | the five parameters of the SVI curve |
| `atm_vol_pct` | float | percent a year | fitted volatility at the forward |
| `rms_vol_error_pct`, `max_vol_error_pct` | float | volatility points | root mean squared and largest error of the fit |
| `share_inside_spread` | float | share | used quotes at which the fit lies between bid and ask |
| `variance_gap_pct` | float | percent | variance over the used strikes from fitted prices, relative to that from mid prices |
| `g_min` | float |  | lowest value of the function that gives the density its sign; below 0 the density is negative |
| `mass` | float |  | integral of the density |
| `mean_over_forward` | float |  | mean of the density divided by the forward |
| `w_min` | float |  | lowest total variance of the curve |
| `slope_left`, `slope_right` | float |  | slopes of the two wings of the curve |
| `mass_below_quotes`, `mass_above_quotes` | float | probability | below the lowest and above the highest used strike |
| `q01`, `q05`, `q50`, `q95`, `q99` | float | multiples of $F$ | quantiles of the density |
| `calendar_gap` | float |  | smallest difference in total variance to the previous fitted expiry, over the $k$ that both quote; below 0 the two curves cross |
| `valid` | bool |  | the density is not negative, integrates to one and has the forward as its mean |
| `status` | text |  | `ok`, or why the expiry has no density |

| Status | Meaning |
| --- | --- |
| `ok` | the expiry has a fitted density |
| `too few put-call pairs` | fewer pairs than `FORWARD_PAIRS` |
| `discount not positive` | the parity line gives a discount factor of 0 or below |
| `too few points` | fewer used puts or calls than `MIN_POINTS_PER_SIDE` |
| `fit did not converge` | the search for the curve stopped early; its parameters are kept |

### Points

One row per out-of-the-money quote of an expiry that has a forward: puts below the forward, calls at or above it.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `root`, `settle`, `asof_time_et`, `expiration` | text |  | as in the quote file |
| `asof_date` | date |  | the trade date |
| `strike` | float | index points | the strike $K$ |
| `right` | text |  | `CALL` or `PUT` |
| `bid`, `ask` | float | index points | the quote |
| `quote_age_seconds` | float | seconds | age of the quote at the snapshot |
| `status` | text |  | `used`, or the first reason that keeps the quote out of the fit |
| `k` | float |  | $\ln(K/F)$ |
| `w_bid`, `w_mid`, `w_ask` | float |  | total variance implied by the bid, the mid and the ask |
| `w_fit` | float |  | total variance of the curve, for used quotes of an expiry with status `ok` |

| Status | Meaning |
| --- | --- |
| `used` | used in the fit |
| `no quote` | the bid or the ask is missing |
| `bid below minimum` | the bid is below `MIN_BID` |
| `ask not above bid` | the ask is at or below the bid |
| `stale` | the quote is older than `MAX_QUOTE_AGE_SECONDS` |
| `no total variance` | no volatility gives the bid, the mid or the ask |

### Loading densities

```python
from pathlib import Path
import numpy as np
from rnd import store

outputs = Path("outputs")
slices = store.load_slices(outputs, "svi_v2", "SPXW", "2026-11-24", "2026-11-24")
points = store.load_points(outputs, "svi_v2", "SPXW", "2026-11-24", "2026-11-24")
row = slices[slices["expiration"] == "2026-12-18"].iloc[0]
strikes = np.linspace(6000, 8500, 6)
density = store.density_from_row(row, strikes)            # per index point
probability = store.distribution_from_row(row, strikes)   # of a close at or below each strike
```

A row whose status is not `ok` has no density, and both functions raise an error for it.

## Index closes

### Closes set

`scripts/run_evaluation.py` stores one close per session in a named closes set, from the first source of `CLOSE_SOURCES` that has one.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `symbol` | text |  | the index |
| `asof_date` | date |  | the session |
| `close` | float | index points | the close |
| `close_timestamp` | timestamp |  | its time at the source; missing for a close from a Yahoo or imported series |
| `source` | text |  | where it came from: asset, symbol and pull, such as `options/SPXW/greeks_eod` |

```python
from pathlib import Path
from evaluation import closes

spx = closes.load(Path("outputs"), "SPX", "thetadata_yahoo", "2026-11-02", "2026-11-27")   # a Series by session
```

### Close check

`scripts/check_closes.py` compares each source's close with the spot that the forwards of the two nearest expiries imply. Its CSV file has one line per session and source.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `asof_date` | date |  | the session |
| `source` | text |  | the source, as in the closes set |
| `close` | float | index points | its close |
| `implied_spot` | float | index points | the spot implied by the forwards; missing without two usable expiries |
| `deviation_bp` | float | basis points | the close relative to the implied spot |
| `root_1`, `root_2` | text |  | roots of the two expiries |
| `expiration_1`, `expiration_2` | text |  | their expirations |
| `tau_1`, `tau_2` | float | years | their times to settlement |

## Row tables

One row per expiry and trade date of every root of the evaluation, with the outcome placed inside the density. The raw, lognormal, corrected and benchmark densities all have a table with these columns; the tables differ in `u`, `z`, `log_density`, `q_forward`, `q_spot`, `in_strict` and `in_extended`.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `root`, `settle`, `asof_time_et`, `expiration` | text |  | as in the quote file |
| `asof_date` | date |  | the trade date |
| `settlement_date` | date |  | the session on which the expiry settles |
| `asof_session_index` | int | sessions | position of the trade date in the trading calendar |
| `sessions_to_expiry` | int | sessions | the horizon |
| `calendar_days` | int | days | calendar days to settlement |
| `closed_days` | int | days | calendar days minus the horizon |
| `tau_years` | float | years | time from the snapshot to settlement |
| `settle_at` | timestamp |  | when the expiry settles |
| `forward` | float | index points | the forward $F$ |
| `atm_total_variance` | float |  | total variance of the curve at the forward |
| `atm_vol_pct` | float | percent a year | fitted volatility at the forward |
| `k_min`, `k_max` | float |  | lowest and highest $\ln(K/F)$ of the used quotes |
| `status` | text |  | as in slices |
| `valid` | bool |  | as in slices |
| `close` | float | index points | the outcome $S_T$: the index close on the settlement date |
| `spot` | float | index points | the index close on the trade date |
| `close_over_forward` | float |  | the outcome divided by the forward |
| `outcome_inside_quotes` | bool |  | the outcome lies between the lowest and the highest used strike |
| `u` | float | probability | the position: the probability the density gave to a close at or below the outcome |
| `z` | float |  | the normal score: the standard normal quantile of the position |
| `log_density` | float |  | log of the density per index point at the outcome, the log score of the row |
| `q_forward`, `q_spot` | float | probability | of a close at or below the forward, and at or below the spot |
| `below_forward`, `below_spot` | bool |  | the outcome was at or below the forward, and at or below the spot |
| `has_close` | bool |  | the outcome is known |
| `passes_screen` | bool |  | the fit passes the quality limits of `scripts/run_evaluation.py` |
| `session_excluded` | bool |  | the trade date is left out |
| `within_horizon` | bool |  | the expiry lies within `MAX_CALENDAR_DAYS` |
| `in_strict` | bool |  | in `in_extended`, with a valid density; at horizons of 1 to 126 sessions these rows are the observations of the paper |
| `in_extended` | bool |  | the row has a density and an outcome, passes the screen, lies within the horizon and is not left out |

### Loading rows

```python
from pathlib import Path
from correction import store as correction_store
from evaluation import store

outputs, evaluation = Path("outputs"), "pm_thetadata_yahoo"
roots = store.stored_roots(outputs, evaluation, "svi_v2")
raw = store.load_rows(outputs, evaluation, "svi_v2", roots, "2026-11-02", "2026-11-27")
tilted = correction_store.load_rows(outputs, evaluation, "svi_v2", "power_g4", roots, "2026-11-02", "2026-11-27")
observations = raw[raw["in_strict"]]
```

`store.load_rows` also reads the lognormal density under the name `svi_v2_lognormal`. `correction_store.load_rows` reads a correction or the benchmark by its name.

## Block results

A block is a range of trade dates. Each density has one folder per block, `results/<start>_<end>/`, written again on every run.

| File | Contents |
| --- | --- |
| `measures.csv` | the accuracy measures, one line per sample, split, horizon and measure |
| `coverage.csv` | the rows of the block by horizon and flag |
| `bucket_shares.csv` | shares of the positions in equal buckets |
| `against_svi_v2_lognormal.csv` | raw density only: its log score minus that of the lognormal density |
| `against_svi_v2.csv` | corrections and benchmark: their log score minus that of the raw density, the gain |
| `against_svi_v2_beta_v1.csv` and the like | their log score minus that of each correction in `COMPARE_WITH` |
| `baseline_measures.csv` | corrections and benchmark: the measures of the raw density on the same rows |
| `figures/` | `centre_by_distance.png`, `width_by_distance.png`, `band_share_by_distance.png`, `gap_forward_by_distance.png` and one bucket chart per headline horizon, such as `buckets_h021.png` |
| `_spec.json` | the settings the block depends on |

### Measures

| `measure` | Definition | Right value |
| --- | --- | --- |
| `centre` | mean of `z`, the center | 0 |
| `width` | variance of `z` | 1 |
| `second_moment` | mean of the squared `z` | 1 |
| `share_low_05`, `share_low_10` | share of positions below 0.05 and below 0.10 | 0.05, 0.10 |
| `share_high_05`, `share_high_10` | share of positions above 0.95 and above 0.90 | 0.05, 0.10 |
| `share_inside_90`, `share_inside_80` | share of positions between those limits | 0.90, 0.80 |
| `gap_forward` | share of closes at or below the forward minus the mean of `q_forward`, the forward gap | 0 |
| `gap_spot` | the same for the spot | 0 |
| `bucket_chi_square` | chi-square of the bucket counts of positions whose windows do not overlap | none |
| `largest_gap` | largest distance between the distribution of those positions and the uniform one | none |

The largest gap of the paper is another number than the stored `largest_gap`. The paper takes all observations of a horizon, through `largest_gap` in `evaluation/gap_curve.py`; the stored measure takes the first set of observations that do not overlap. At 21 sessions, for the raw density on trade dates from 2017-05-01 to 2026-11-27, they are 0.137 and 0.144.

### Columns of measures.csv and baseline_measures.csv

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `sample` | text |  | `strict`, the rows with `in_strict`, or `extended`, those with `in_extended` |
| `split` | text |  | `all`; at short horizons also `no_closed_days` and `closed_days_inside`, by weekends and holidays in the window |
| `distance` | int | sessions | the horizon |
| `measure` | text |  | the measure |
| `right_value` | float | as the measure | its value when the densities are correct |
| `rows` | int | rows | the rows of the group |
| `overlap` | float |  | mean number of rows that share a row's window, partial shares counted as fractions |
| `effective_rows` | float | rows | `rows` divided by `overlap`: the number of independent rows they count as |
| `clipped_rows` | int | rows | rows whose position lies closer to 0 or 1 than `POSITION_CLIP` |
| `estimate` | float | as the measure | the measure on all rows |
| `band_low`, `band_high` | float | as the measure | its confidence band, widened for overlap |
| `band_degrees` | float |  | degrees of freedom of the band |
| `no_overlap_rows` | int | rows | rows of the first set whose windows do not overlap |
| `no_overlap_value` | float | as the measure | the measure on that set |
| `range_low`, `range_high` | float | as the measure | the range of that value when the densities are correct |
| `inside_range` | bool |  | the value lies in the range |
| `starts` | int | sets | number of sets without overlap, one per starting row |
| `lowest`, `mean`, `highest` | float | as the measure | the measure over those sets |
| `buckets` | int | buckets | number of buckets of the chi-square test |

### Columns of the comparison files

These are the columns of every file whose name starts with `against_`. The paper multiplies the log score differences by 100.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `sample` | text |  | as in `measures.csv` |
| `distance` | int | sessions | the horizon |
| `rows`, `rows_left_out` | int | rows | rows compared, and rows left out because one of the two has no log density |
| `overlap` | float |  | as in `measures.csv` |
| `effective_rows` | float | rows | as in `measures.csv` |
| `estimate` | float | log score | mean difference |
| `band_low`, `band_high` | float | log score | its confidence band, widened for overlap |
| `no_overlap_rows` | int | rows | rows of the first set whose windows do not overlap |
| `no_overlap_value` | float | log score | mean difference on that set |
| `test_value` | float |  | $t$ statistic of that mean |
| `range_low`, `range_high` | float |  | the range of the statistic when the two densities score alike |
| `inside_range` | bool |  | the statistic lies in the range |
| `starts` | int | sets | number of sets without overlap |
| `lowest`, `mean`, `highest` | float | log score | mean difference over those sets |

### Bands at single horizons

The comparison files and `measures.csv` widen each band for the overlap of the windows. The paper does this for the accuracy measures too, but its table of log score differences at single horizons and its figure of the lead over the benchmark use a block bootstrap over trade dates. The estimates are the same and the bands differ, so `4_results.ipynb`, which shows the stored band, gives another band than the paper for the same difference.

For the log score of the raw density minus that of the benchmark, on trade dates from 2017-05-01 to 2026-11-27, times 100:

| Horizon | Estimate | Stored band | Band in the paper |
| --- | --- | --- | --- |
| 10 sessions | 2.6 | −0.4 to 5.6 | 0.5 to 4.9 |
| 21 sessions | 0.4 | −4.7 to 5.5 | −2.9 to 4.0 |

The stored line is in `against_svi_v2.csv` of the benchmark, with the opposite sign. The [configuration](configuration.md#numbers-that-no-stored-run-holds) says how to get the paper's bands.

### Columns of coverage.csv

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `distance` | int | sessions | the horizon |
| `rows` | int | rows | all rows |
| `ok` | int | rows | rows with status `ok` |
| `has_close`, `passes_screen`, `session_excluded`, `within_horizon`, `in_extended`, `in_strict` | int | rows | rows with each flag |
| `median_calendar_days` | float | days | median calendar days to settlement |

### Columns of bucket_shares.csv

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `sample` | text |  | as in `measures.csv` |
| `distance` | int | sessions | a headline horizon |
| `row_set` | text |  | `all`, or `no_overlap` for the first set without overlap |
| `rows` | int | rows | the rows of the set |
| `bucket` | int |  | the bucket of `u`, counted from 1 |
| `share` | float | share | the rows in it |

### Loading block results

```python
from pathlib import Path
from correction import store as correction_store
from evaluation import store

outputs, evaluation, window = Path("outputs"), "pm_thetadata_yahoo", ("2017-05-01", "2026-11-27")
measures = store.load_block(outputs, evaluation, "svi_v2", window)["measures"]
center = measures[(measures["sample"] == "strict") & (measures["split"] == "all") & (measures["measure"] == "centre")]
block = correction_store.load_block(outputs, evaluation, "svi_v2", "power_g4", window)
gain = block["comparison"]       # log score minus that of the raw density
baseline = block["baseline"]     # the raw density on the same rows
```

## Beta curve tables

`scripts/run_correction.py` writes one curves file per fit date, with one row per horizon.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `roots` | text |  | the roots folder |
| `fit_date` | date |  | the fit date |
| `distance` | int | sessions | the horizon of the curve |
| `pool_low`, `pool_high` | int | sessions | the horizons that train it |
| `training_rows` | int | rows | its training rows |
| `training_windows` | int | windows | windows of this length, one after the other, that the training rows span |
| `first_training_asof_date` | date |  | first trade date of the training rows |
| `last_training_settlement` | date |  | last settlement date of the training rows |
| `status` | text |  | [status of the fit](#status-of-a-fit) |
| `shape_low`, `shape_high` | float |  | the two shapes of the beta distribution |
| `log_likelihood` | float |  | log likelihood of the fit |
| `mean_position` | float | probability | mean of the fitted beta distribution |

```python
from pathlib import Path
from review import compare

curves = compare.load_curves(Path("outputs"), "pm_thetadata_yahoo", "svi_v2", "beta_v1", ("2026-11-02", "2026-11-02"))
```

## Calendar regression tables

`scripts/run_state_correction.py` writes three tables. The regression has two steps: the first fits the shift of the normal score, in columns that start with `centre_`; the second fits its stretch, in columns that start with `width_`.

### State

One row per row of the raw row table, with the five variables a regression can use.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `root`, `expiration` | text |  | the expiry |
| `asof_date` | date |  | the trade date |
| `sessions_to_expiry` | int | sessions | the horizon $h$ |
| `log_distance` | float |  | $\ln h$ |
| `closed` | float |  | log of calendar days over sessions to settlement |
| `skew` | float |  | slope of $\sqrt{w(k)}$ at the forward, with $w$ the total variance and $k = \ln(K/F)$ |
| `vol` | float |  | log of the at-the-money volatility per session, from the expiry nearest `VOL_REFERENCE_DISTANCE` |
| `move` | float | standard deviations | index return over the last `MOVE_SESSIONS` sessions, in units of the volatility at their start |
| `vol_reference_sessions` | int | sessions | the horizon of the expiry that gives `vol` |

### Fits

One row per fit date.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `roots` | text |  | the roots folder |
| `fit_date` | date |  | the fit date |
| `status` | text |  | [status of the fit](#status-of-a-fit) |
| `training_rows` | int | rows | its training rows |
| `training_trade_dates` | int | sessions | their trade dates |
| `rows_without_state` | int | rows | training rows left out because a variable is missing |
| `rows_at_floor` | int | rows | squared residuals raised to the floor before the log |
| `first_training_asof_date`, `last_training_settlement` | date |  | first trade date and last settlement date of the training rows |
| `centre_constant` | float | per square root of a year | the price of risk $\theta_0$ of the shift |
| `width_constant` | float |  | constant of the second step |
| `centre_r_squared`, `width_r_squared` | float |  | $R^2$ of each step |
| `centre_rmse`, `width_rmse` | float |  | root mean squared error of each step |
| `level` | float |  | level of the squared stretch |

The other columns follow from the settings. `CENTRE_VARIABLES` and `WIDTH_VARIABLES` accept any of `log_distance`, `closed`, `skew`, `vol` and `move`, and each variable in a list adds its columns to that step:

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `centre_` or `width_` and the variable | float | | its coefficient |
| the same with `_error` at the end | float | | standard error, widened for overlapping windows |
| the same with `_classic_error` at the end | float | | ordinary standard error |
| `mean_` and the variable | float | | its mean over the training rows; for `skew`, `vol` and `move`, which enter as deviations from it |

The two constants have an `_error` and a `_classic_error` column too. As set, the script uses no variable in the first step and `log_distance` and `closed` in the second, so the coefficients are `width_log_distance` and `width_closed`.

### Params

One row per row of the raw row table.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `root`, `expiration` | text |  | the expiry |
| `asof_date` | date |  | the trade date |
| `sessions_to_expiry` | int | sessions | the horizon |
| `fit_date` | date |  | the fit in force on the trade date |
| `status` | text |  | its status |
| `training_rows` | int | rows | its training rows |
| `last_training_settlement` | date |  | the last settlement date it learned from |
| `shift` | float | normal score | the shift of the row |
| `stretch` | float |  | the stretch of the row; 1 leaves the width as it is |
| `reason` | text |  | [why the row is or is not corrected](#reason-of-a-row) |

```python
from pathlib import Path
from correction import store
from datapull import storage
from review import compare

outputs, evaluation, day = Path("outputs"), "pm_thetadata_yahoo", "2026-11-25"
fits = compare.load_fits(outputs, evaluation, "svi_v2", "calendar_v1", ("2017-05-01", "2026-11-27"))
roots = store.raw_roots(outputs, evaluation, "svi_v2")
params = store.load_params(outputs, evaluation, "svi_v2", "calendar_v1", roots, day, day)
folder = store.correction_folder(outputs, evaluation, "svi_v2", "calendar_v1")
state = storage.load(folder, "options", "_".join(roots), "state", day, day)
```

## Tilt tables

`scripts/run_tilt_correction.py` writes fits and params for the power tilt and for the Sharpe shift.

### Tilt fits

One row per fit date. A fixed price of risk has one fit date and learns from no row.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `roots` | text |  | the roots folder |
| `fit_date` | date |  | the fit date |
| `status` | text |  | [status of the fit](#status-of-a-fit) |
| `training_rows` | int | rows | training rows settled before the fit date; 0 with a fixed price |
| `training_trade_dates` | int | sessions | their trade dates |
| `rows_left_out` | int | rows | training rows whose gain cannot be computed |
| `first_training_asof_date`, `last_training_settlement` | date |  | first trade date and last settlement date of the training rows; missing with a fixed price |
| `price_of_risk` | float |  | the risk aversion $\gamma$ of the power tilt, or the Sharpe ratio $\lambda$ a year of the Sharpe shift |
| `training_gain` | float | log score | mean gain over the training rows at that price; missing with a fixed price |

### Tilt params

One row per row of the raw row table.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `root`, `expiration` | text |  | the expiry |
| `asof_date` | date |  | the trade date |
| `sessions_to_expiry` | int | sessions | the horizon |
| `fit_date` | date |  | the fit in force on the trade date |
| `status` | text |  | its status |
| `training_rows` | int | rows | its training rows |
| `last_training_settlement` | date |  | the last settlement date it learned from |
| `price_of_risk` | float |  | the price of risk of that fit |
| `log_cap` | float |  | power tilt: the $\ln(K/F)$ above which the weight stays flat |
| `log_normaliser` | float |  | power tilt: log of the constant that makes the tilted density integrate to one |
| `mean_log_return`, `variance_log_return` | float |  | power tilt: mean and variance of $\ln(S_T/F)$ under the tilted density |
| `reason` | text |  | [why the row is or is not corrected](#reason-of-a-row) |

The Sharpe shift has these two columns in place of the four of the power tilt:

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `shift` | float | normal score | the price of risk times the square root of the horizon in years |
| `stretch` | float |  | always 1; missing, like `shift`, when the fit in force is not `ok` |

```python
from pathlib import Path
from correction import store
from review import compare

outputs, evaluation = Path("outputs"), "pm_thetadata_yahoo"
fits = compare.load_fits(outputs, evaluation, "svi_v2", "power_v1", ("2017-05-01", "2026-11-27"))
roots = store.raw_roots(outputs, evaluation, "svi_v2")
params = store.load_params(outputs, evaluation, "svi_v2", "power_v1", roots, "2026-11-25", "2026-11-25")
```

## Status and reason values

### Status of a fit

| Status | Where | Meaning |
| --- | --- | --- |
| `ok` | all | fitted and used |
| `too few rows` | all | fewer training rows than `MIN_TRAINING_ROWS` |
| `too few windows` | beta curve | the training rows span fewer windows than `MIN_TRAINING_WINDOWS` |
| `fit did not converge` | beta curve | the likelihood search stopped early |
| `design not full rank` | calendar regression | the variables cannot be told apart |
| `warm-up` | calendar regression | one of the first `WARM_UP_FITS` fits: fitted, not used |
| `at the search limit` | power tilt | the best risk aversion is the largest one searched; not used |

### Reason of a row

The first reason that applies is kept. The regression and the tilts store it in params; the beta curve only prints the counts.

| Reason | Where | Meaning |
| --- | --- | --- |
| `corrected` | all | the row is corrected |
| `no position` | all | the raw row has no density or no outcome |
| `no fit date in force` | all | the trade date lies before the first fit date |
| a status other than `ok` | all | the status of the fit in force |
| `distance past the last curve` | beta curve | the horizon is longer than `MAX_DISTANCE` |
| `no state` | calendar regression | a variable of the row is missing |
| `no cap above the forward` | power tilt | no used quote lies above the forward |

## Benchmark tables

`scripts/run_garch.py` writes the model under `outputs/garch/` and the benchmark's row table and block results under the evaluation.

### Benchmark fits

One row per fit date of the GJR-GARCH model.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `fit_date` | date |  | the fit date |
| `first_return_date`, `last_return_date` | date |  | first and last session of the returns |
| `returns` | int | returns | number of daily returns |
| `start_variance` | float | per session | variance of the returns, which starts the filter |
| `mu` | float | per session | mean daily log return |
| `omega`, `alpha`, `gamma`, `beta` | float |  | parameters of the variance equation, for log returns that are not in percent |
| `log_likelihood` | float |  | log likelihood of the fit |
| `kappa` | float |  | mean of the squared shocks below zero, those above zero counted as 0; 0.5 for a symmetric distribution |
| `persistence` | float |  | `alpha` + `gamma` × `kappa` + `beta` |
| `long_run_variance` | float | per session | `omega` / (1 − `persistence`) |
| `raw_pool_mean`, `raw_pool_sd` | float |  | mean and standard deviation of the shocks before they are standardized |
| `library`, `library_version` | text |  | the package that made the fit, and its version |

### Benchmark daily state

One row per trade date.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `asof_date` | date |  | the trade date |
| `fit_date` | date |  | the fit in force |
| `close` | float | index points | the Yahoo close of the trade date |
| `log_return` | float |  | log return of the trade date |
| `variance` | float | per session | the model's variance for that return |
| `next_variance` | float | per session | the variance for the next session, where the simulated paths start |
| `pool_size` | int | shocks | past shocks that the paths draw from; 0 with normal shocks |
| `raw_pool_mean`, `raw_pool_sd` | float |  | mean and standard deviation of those shocks before they are standardized |
| `kappa`, `persistence` | float |  | as in the fits, for the shocks up to the trade date |
| `bandwidth` | float |  | bandwidth of the kernel density of the shocks; missing with normal shocks |

### Benchmark rows

The benchmark's row table has the columns of the [row tables](#row-tables). A row without a value keeps missing entries in `u`, `z`, `log_density`, `q_forward` and `q_spot`; the run prints how many rows there are for each reason.

| Reason | Meaning |
| --- | --- |
| `valued` | the row has a benchmark value |
| `no close` | the outcome is not known |
| `past the horizon` | the expiry lies beyond `MAX_CALENDAR_DAYS` |
| `no spot` | the trade date has no close |
| `no fit in force` | the trade date lies before the first fit date |

### Loading the benchmark

```python
from pathlib import Path
from garch import store

outputs = Path("outputs")
fits = store.load_fits(outputs, "gjr_fhs_v1", "SPX", "2026-01-01", "2026-11-27")
daily = store.load_daily(outputs, "gjr_fhs_v1", "SPX", "2026-11-02", "2026-11-27")
```

Fits exist on fit dates only, so `load_fits` prints the other sessions as having no file.

## Study tables

A study writes its CSV files into `results/<start>_<end>/` of its folder, again on every run.

### Pooled gains

`pooled_gain.csv` has one line per pair of densities and range of horizons, with bands from a block bootstrap over trade dates. The ranges are the buckets of `DISTANCE_BUCKETS` and then all of them together.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `this`, `other` | text |  | the two densities; the raw one is called `svi_v2` |
| `distance_low`, `distance_high` | int | sessions | the range of horizons |
| `rows` | int | rows | rows with a log density in both tables |
| `trade_dates` | int | sessions | their trade dates |
| `estimate` | float | log score | mean log score of `this` minus that of `other` |
| `spread` | float | log score | standard deviation over the bootstrap draws |
| `band_low`, `band_high` | float | log score | confidence band |
| `win_rate` | float | share | rows on which `this` scores higher |
| `win_low`, `win_high` | float | share | its confidence band |

`mix_weight.csv` has one line per option-implied density, benchmark and range.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `density`, `benchmark` | text |  | the two densities that are mixed |
| `distance_low`, `distance_high` | int | sessions | the range of horizons |
| `rows` | int | rows | the rows |
| `weight`, `weight_low`, `weight_high` | float | share | weight of `density` in the mix with the best log score, and its band |
| `mix_gain` | float | log score | mean log score of that mix minus that of `density` alone |

### Price of risk

The four files of this study have one line per group, or per density and group. The groups are:

| `group_kind` | `group` | Rows |
| --- | --- | --- |
| `all` | `all` | every horizon that `DISTANCE_BUCKETS` covers, 1 to 252 sessions as set |
| `distance` | such as `21` | one horizon |
| `bucket` | such as `6-21` | one bucket of horizons |
| `volatility` | such as `1 of 3` | the trade dates of one volatility group, at every horizon the row table holds |

The paper pools horizons 1 to 126 in its column over all horizons and in its panel by volatility, so the lines `all` and `volatility` of `risk_price_v1` differ from it. The [configuration](configuration.md#numbers-that-no-stored-run-holds) says how to get the paper's numbers.

`price_of_risk.csv`:

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `group_kind`, `group` | text |  | the group |
| `rows` | int | rows | its rows |
| `trade_dates` | int | sessions | their trade dates |
| `risk_aversion` | float |  | the risk aversion with the highest log score |
| `risk_aversion_spread`, `risk_aversion_low`, `risk_aversion_high` | float |  | standard deviation over the bootstrap draws, and confidence band |
| `at_search_limit` | bool |  | the risk aversion is the largest one searched |
| `sharpe` | float | a year | the Sharpe ratio |
| `sharpe_spread`, `sharpe_low`, `sharpe_high` | float | a year | standard deviation over the draws, and confidence band |

`premium.csv`:

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `density`, `group_kind`, `group` | text |  | the density and the group |
| `rows` | int | rows | its rows |
| `years` | float | years | years to settlement summed over the rows |
| `implied` | float | a year | mean log return over the forward that the density implies; 0.1 is 10 percent |
| `realised` | float | a year | mean log return over the forward that was realized |
| `gap` | float | a year | realized minus implied |
| `gap_spread`, `gap_low`, `gap_high` | float | a year | standard deviation over the draws, and confidence band |

`variance_ratio.csv`:

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `density`, `group_kind`, `group` | text |  | the density and the group |
| `rows` | int | rows | its rows |
| `ratio`, `ratio_low`, `ratio_high` | float |  | squared errors of the log return about the density's mean, summed, over its variance, summed; and the band |

`gain_by_price.csv`, for the groups `all` and `bucket`:

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `method` | text |  | `power` or `sharpe` |
| `group_kind`, `group` | text |  | the group |
| `price_of_risk` | float |  | a risk aversion, or a Sharpe ratio a year |
| `gain`, `gain_low`, `gain_high` | float | log score | mean gain over the raw density at that price, and its band |

### Large index moves

`events.csv` has one line per density, sample, horizon and level. A level is a number of at-the-money standard deviations of the log return above or below the forward; level 0 is the forward itself.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `density` | text |  | the density; the raw one is called `svi_v2` |
| `sample` | text |  | as in `measures.csv` |
| `distance` | int | sessions | the horizon |
| `level` | int | standard deviations | the level |
| `rows` | int | rows | the rows |
| `overlap` | float |  | as in `measures.csv` |
| `effective_rows` | float | rows | as in `measures.csv` |
| `priced` | float | probability | mean probability the density gave to a close at or below the level |
| `happened` | float | share | closes at or below the level |
| `gap`, `band_low`, `band_high` | float | probability | `happened` minus `priced`, and its band, widened for overlap |
| `brier` | float |  | mean squared error of the probability, the Brier score |
| `brier_gain`, `brier_gain_low`, `brier_gain_high` | float |  | Brier score of the raw density minus this one, and its band |

The study also stores the benchmark's probabilities, one file per trade date, under `options/<roots>/<run>_<benchmark>/` of its folder.

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `root`, `expiration` | text |  | the expiry |
| `asof_date` | date |  | the trade date |
| `sessions_to_expiry` | int | sessions | the horizon |
| `chance_minus_2`, `chance_minus_1`, `chance_0`, `chance_plus_1`, `chance_plus_2` | float | probability | of a close at or below each level; missing for a row without a benchmark value |

### Loading studies

```python
from pathlib import Path
from study import benchmark, store

outputs, evaluation = Path("outputs"), "pm_thetadata_yahoo"
block = store.load_block(outputs, evaluation, store.folder_name("svi_v2", "pooled_v1"), ("2017-05-01", "2026-11-27"))
gain = block["tables"]["pooled_gain.csv"]
folder = benchmark.study_folder(outputs, evaluation, "svi_v2", "events_v1")
chances = benchmark.load_chances(folder, ["SPXW", "SPXPM", "SPXQ"], "svi_v2", "gjr_fhs_v1", "2026-11-02", "2026-11-27")
```

`store.load_block` returns the settings under `spec` and every CSV file under `tables`, by file name.

## Demo files

`scripts/run_demo.py` uses the option root and the index `DEMO` and the name `demo`, so its files never mix with those of the S&P 500.

| Folder | Contents |
| --- | --- |
| `outputs/demo/market/source/` | the made-up market as ordinary files: `closes.csv`, `quotes/<YYYY-MM>.parquet` and `_spec.json` with its settings |
| `outputs/demo/recovery/` | `expiries.csv` and `densities.png`, fitted against true densities |
| `data/options/DEMO/quote/` | the quotes as imported |
| `data/yahoo/DEMO/daily/` | the closes as imported |
| `outputs/rnd/demo/` | the density tables |
| `outputs/closes/index/DEMO/demo/` | the closes set |
| `outputs/evaluation/demo/` | row tables and block results, in `demo/` and `demo_lognormal/` |

The files of the made-up market have the form that the import scripts expect. `closes.csv` has the columns `date` and `close`; the quote files have `quote_date`, `expiration`, `strike`, `right`, `bid` and `ask`.

`expiries.csv` has one line per expiry:

| Column | Type | Unit | Meaning |
| --- | --- | --- | --- |
| `asof_date` | date | | the trade date |
| `expiration` | date | | the expiration |
| `distance` | int | sessions | the horizon |
| `status` | text | | as in [slices](#slices) |
| `valid` | bool | | as in [slices](#slices) |
| `close` | float | index points | the made-up close of the trade date |
| `forward` | float | index points | the fitted forward |
| `largest_probability_difference` | float | probability | largest difference between the fitted and the true probability of a close at or below a strike |
| `forward_over_close_minus_1` | float | | the fitted forward against the true one, which is the close |

The demo also adds one row per session and one for the closes to `data/manifest.csv`.

## Known points in the data

- The Yahoo bar of 2021-08-11 gives a close of 4442.41 index points, against 4447.70 from ThetaData. In the runs on the closes set `thetadata_yahoo`, only the returns of the benchmark use it; the robustness run `pm_yahoo`, whose closes all come from Yahoo, uses it as a close too.
- ThetaData returned an empty answer or an error for some sessions of the option quotes. These sessions have no quote file and no densities:

| Root | Sessions from 2012-06-01 to | Empty | Error | Without quotes |
| --- | --- | --- | --- | --- |
| `SPXW` | 2026-11-27 | 19 | 1 | 20 |
| `SPXPM` | 2017-04-28 | 17 | 8 | 25 |
| `SPXQ` | 2014-07-02 | 8 | 0 | 8 |

| Roots | Status | Sessions |
| --- | --- | --- |
| all three | empty | 2012-06-11, 2012-12-28, 2013-07-19, 2013-09-24, 2013-11-25, 2013-12-03, 2013-12-19, 2014-03-28 |
| `SPXW`, `SPXPM` | empty | 2014-09-16, 2014-09-29, 2014-11-19, 2014-12-29, 2015-04-30, 2015-05-08, 2015-05-22, 2015-06-19, 2015-11-03 |
| `SPXW` | empty | 2019-08-28, 2022-10-21 |
| `SPXW` | error | 2019-05-14 |
| `SPXPM` | error | 2013-04-09, 2013-06-13, 2016-01-07, 2016-02-16, 2016-05-03, 2016-05-13, 2016-05-23, 2017-02-21 |

`SPXPM` is pulled until 2017-04-28, and `SPXQ` returned nothing after 2014-07-02. The `greeks_eod` pull of `SPXW` starts on 2017-01-03 and is empty on 2019-08-28 and 2022-10-21, so the closes of the other sessions come from the next sources:

| Source of `thetadata_yahoo` | Closes | Sessions |
| --- | --- | --- |
| `options/SPXW/greeks_eod` | 2,488 | 2017-01-03 to 2026-11-27 |
| `index/SPX/eod` | 1 | 2022-10-21 |
| `yahoo/SPX/daily` | 1,155 | 2012-06-01 to 2016-12-30, and 2019-08-28 |
