# How Accurate Are Option-Implied Probabilities?

Code for the paper *How Accurate Are Option-Implied Probabilities? Evidence from Daily S&P 500 Expiries* (Alexander Rom, University of Southern California, December 2026).

The code turns closing S&P 500 option quotes into one risk-neutral density per expiry and trade date, checks those densities against what the index did, corrects them for the equity premium, and compares them with a benchmark built from past returns alone.

## Main results

An observation is one expiry on one trade date, and its horizon is the number of trading days to expiry. The results cover 71,227 observations on trade dates from 2017-05-01 to 2026-11-27, at horizons of 1 to 126 trading days.

- At one day, the probabilities are close to correct. At one month, or 21 trading days, a close at or below the forward price was priced at 43.0 percent and occurred 32.4 percent of the time.
- This shift grows with the square root of the horizon, as it would for an index with a Sharpe ratio near 0.6 a year.
- A power tilt, which reweights the density for risk aversion, corrects the shift. With risk aversion fixed at 4 it does as well as with an estimated one.
- The option-implied densities beat the benchmark at horizons up to two weeks as quoted, and up to one month once corrected.

## Quick start

The demo needs no data and no account. The pinned packages were installed with Python 3.14.0.

```
git clone https://github.com/Arom-MFE/implied-distributions.git
cd implied-distributions
python3.14 -m venv venv
venv/bin/python -m pip install -r requirements.txt
venv/bin/python scripts/run_demo.py
```

The script takes about two minutes:

1. It makes up an index and one year of option quotes from a known density.
2. It fits densities to those quotes with the code used for the paper.
3. It compares the fitted densities with the true ones and scores them against the made-up closes.

![Fitted and true densities of the demo at seven horizons](docs/img/demo_densities.png)

The figure is written to `outputs/demo/recovery/`, next to a table of every expiry, `expiries.csv`. The script prints the folders of the densities and scores at the end.

Two notebooks show the demo's results: `1_density.ipynb` and `2_accuracy.ipynb`. The script prints the names to set in their first cell.

Notebooks need an editor that opens them and one more package:

```
venv/bin/python -m pip install ipykernel==7.4.0
```

The demo does not cover the corrections, the benchmark, or the studies of risk aversion and of large index moves.

## How it works

| Step | Script in `scripts/` | What it does | Writes to |
| --- | --- | --- | --- |
| Data | `pull_data.py` | pulls quotes and index closes | `data/` |
| Own data | `import_quotes.py`, `import_closes.py` | stores your own files instead | `data/` |
| Densities | `run_rnd.py` | fits a volatility smile (SVI) to each expiry and derives its density | `outputs/rnd/` |
| Close check | `check_closes.py` | compares the sources of the index close | `outputs/closes/checks/` |
| Accuracy | `run_evaluation.py` | places each outcome in its density and scores the densities | `outputs/closes/`, `outputs/evaluation/` |
| Corrections | `run_correction.py` | beta curve | `outputs/evaluation/` |
| | `run_state_correction.py` | calendar regression | `outputs/evaluation/` |
| | `run_tilt_correction.py` | power tilt and Sharpe shift | `outputs/evaluation/` |
| Benchmark | `run_garch.py` | simulates densities from past returns with a GJR-GARCH model | `outputs/garch/`, `outputs/evaluation/` |
| Studies | `run_pooled.py` | log score differences over ranges of horizons | `outputs/evaluation/` |
| | `run_risk_price.py` | the price of risk, meaning the risk aversion or Sharpe ratio that fits the outcomes best | `outputs/evaluation/` |
| | `run_events.py` | the probabilities of large index moves | `outputs/evaluation/` |

Every script has its settings at the top and saves them with its results, so a run never mixes two sets of settings. On a second run the slow work, such as pulls, densities and the benchmark, is kept as stored, and the rest is made again.

## Repository layout

```
scripts/        one script per step, with its settings at the top
datapull/       data pulls, trading calendar, option roots, file storage
ingest/         import of your own quotes and closes
rnd/            quotes to forward, smile and density
evaluation/     closes, outcomes, accuracy measures and their bands
correction/     beta curve, calendar regression, power tilt, Sharpe shift
garch/          the benchmark
study/          pooled gains, price of risk, large index moves
review/         tables and figures of the notebooks
demo/           the made-up market
docs/           settings of every script, columns of every table
1_density.ipynb to 4_results.ipynb    the stored results, step by step
data/           pulled and imported data, not in the repository
outputs/        results, not in the repository
```

## Reproducing the paper

### Data

The pulls need ThetaData subscriptions for options and for indexes. Put both keys in a file `.env` in the repository root:

```
THETADATA_OPTIONS_API_KEY=your options key
THETADATA_INDEX_API_KEY=your index key
```

Each line is one entry of `scripts/pull_data.py`. The ThetaData pulls end on 2026-11-27, except that of `SPXPM` and `SPXQ`, which ends on 2017-04-28. The Yahoo series ignores the end date; the paper's runs to 2026-12-04.

| Entry | Symbols | First date | Key | Used for |
| --- | --- | --- | --- | --- |
| `quote` | `SPXW` | 2012-06-01 | options | the densities |
| `quote` | `SPXPM`, `SPXQ` | 2012-06-01 | options | the densities of the early years |
| `greeks_eod` | `SPXW` | 2017-01-03 | options | 2,488 of the 3,644 index closes |
| `eod` | `SPX` | 2022-01-03 | index | 1 close |
| `daily` | `SPX` | 1988-01-04 | none, Yahoo Finance | 1,155 closes, and the returns of the benchmark |

The data of the paper was pulled in late November and early December 2026, the option and index data with version 1.0.18 of the `thetadata` library.

The script as set does not make these pulls; the [configuration](docs/configuration.md#pulls) gives the settings of each. Open interest, the VIX and the 5-minute bars are not needed.

### Commands

Run the scripts in this order, each as `venv/bin/python scripts/<script>`. A script listed with several runs needs [other settings for each run](docs/configuration.md#order-and-settings).

| Script | Runs |
| --- | --- |
| `pull_data.py` | the pulls above |
| `run_rnd.py` | `svi_v2`, the raw density: the one before any correction |
| `run_evaluation.py` | `pm_thetadata_yahoo`, the accuracy of the raw density |
| `run_correction.py` | `beta_v1` |
| `run_state_correction.py` | `calendar_v1` |
| `run_tilt_correction.py` | `power_v1`, `sharpe_v1`, `power_g1`, `power_g2`, `power_g4` |
| `run_garch.py` | `gjr_fhs_v1`, the benchmark |
| `run_pooled.py` | `pooled_v1` |
| `run_risk_price.py` | `risk_price_v1` |
| `run_events.py` | `events_v1` |
| `run_tilt_correction.py` | `power_q999`, for robustness |
| `run_evaluation.py` | `pm_thetadata`, `pm_yahoo`, for robustness |

On one computer, each tilt took 39 to 115 seconds, `pooled_v1` about 3 minutes, `risk_price_v1` 16 minutes and `events_v1` 56 minutes. The densities took 37 minutes for 754 trade dates of `SPXW`.

### Notebooks

| Section of the paper | Where its results are |
| --- | --- |
| 2, the density | `1_density.ipynb` |
| 3, accuracy | `2_accuracy.ipynb` |
| 4, corrections | `3_corrections.ipynb` |
| 5, evaluation | `4_results.ipynb`, parts 1 to 6; the benchmark model is in `3_corrections.ipynb` |
| 6, price of risk | `4_results.ipynb`, parts 7 and 8 |
| 7.1, sensitivity | the stored robustness runs, and the same functions applied to the stored rows |

A few numbers of the paper are in none of these runs; the configuration says [how to get them](docs/configuration.md#numbers-that-no-stored-run-holds).

### Terms

| Paper | Code |
| --- | --- |
| horizon | `distance`, `sessions_to_expiry` |
| observation | a row with `in_strict`, sample `strict`, at a distance of 1 to 126 |
| raw density, benchmark density | `svi_v2`, `gjr_fhs_v1` |
| outcome | `close` |
| position, normal score | `u`, `z` |
| center | `centre` |
| tail shares | `share_low_05`, `share_high_05` |
| forward gap | `gap_forward` |
| largest gap | `largest_gap` in `evaluation/gap_curve.py` |
| log score | `log_density` |
| gain, times 100 | `estimate` in the files `against_svi_v2.csv` |
| estimated | `learned` |
| realized | `realised`, `happened` |

## Using your own data

1. At the top of `scripts/import_quotes.py`, set the file, the option root and the column names, and run it. Your files go in `my_data/`, which git ignores, or anywhere else with `SOURCE` set to it. Each row needs a trade date, an expiration, a strike, a call or put label, a bid and an ask.
2. Do the same in `scripts/import_closes.py` with a daily series of index closes. Each row needs a date and a close.
3. In `scripts/run_rnd.py`, set `ROOTS`, `START` and `END`, and give the run a new `RUN_NAME`.
4. In `scripts/run_evaluation.py`, set the same roots, your dates and new names. Use `("yahoo", "SPX", "daily")` as the only entry of `CLOSE_SOURCES`: imported closes are stored under that name.
5. Go on with the corrections and the benchmark, with the same names and dates.

Three conditions apply:

- The option root is `SPXW`, `SPXPM` or `SPXQ`, whose options settle at the index close.
- The quotes are from 2012 or later, where the trading calendar starts.
- The closes have no missing trading day, and they start years before the first quotes if you want the benchmark.

## Limits

- The code covers one index, the S&P 500, and only options that settle at its close.
- ThetaData is the only option data vendor built in; other quotes come in through files.
- The smile fit starts its search from one point, so it can end at a poor curve or fail.
- The demo shows that the fit recovers a known density, not that market prices are accurate.
- The benchmark draws from past daily returns. With a short history, a large move can lie outside everything it can draw, and the run stops.

## Documentation

- [Configuration](docs/configuration.md): the settings of every script, and those of every run of the paper.
- [Data reference](docs/data_reference.md): the columns of every stored table, and how to load it.

## Citation

```bibtex
@unpublished{rom2026optionimplied,
  author = {Rom, Alexander},
  title  = {How Accurate Are Option-Implied Probabilities? {E}vidence from Daily {S\&P} 500 Expiries},
  note   = {Working paper, University of Southern California},
  year   = {2026},
  month  = dec
}
```

Questions: arom@usc.edu
