# Energy market analysis: day-ahead power price forecasting for Germany and Luxembourg

Hourly day-ahead electricity prices for the DE-LU bidding zone, forecast with only the information that exists before the auction closes, and validated over a full year of out-of-sample delivery days.

- **Dashboard:** https://breeganzo.github.io/de-lu-power-price-forecast/ (source in [`docs/`](docs/index.html))
- **Report:** [`docs/report.pdf`](docs/report.pdf), source in [`docs/report.md`](docs/report.md)
- **Detailed results:** [`outputs/model_results.md`](outputs/model_results.md) and [`outputs/data_qa_report.md`](outputs/data_qa_report.md)

This is an independent project. It is not coursework and not client work.

## Results

Test period: 1 December 2025 to 30 November 2026, 365 delivery days, 8,760 hours. Every forecast is out of sample: the models are refitted for each delivery day on all earlier days.

| Model | Mean absolute error (€/MWh) | Against naive | Available before the auction |
|-------|-----------------------------|---------------|------------------------------|
| Seasonal naive (same hour last week) | 43.68 | baseline | yes |
| Ridge regression, 26 base features | 30.48 | -30.2% | yes |
| **LightGBM, 26 base features** | **29.35** | **-32.8%** | **yes** |
| LightGBM, base + TSO forecasts | 16.92 | -61.3% | no, see below |

What the numbers say, including the parts that are not flattering:

- **The base model cuts the error by a third** against the standard benchmark, and the difference is significant (Diebold-Mariano statistic 6.17 on daily losses, p < 0.001).
- **The gain comes from the features, not from the model class.** LightGBM is only 3.7% better than a ridge regression on the same inputs.
- **Forecasts of tomorrow's wind, solar and load are worth more than everything else combined.** Adding them halves the error again. But the public versions of those forecasts are not reliably out before the auction closes: on the day this was written, tomorrow's wind and solar forecast was still not published two hours after the close. That row shows the value of forecast information, not a result you could have traded on with public data.
- **The 90% prediction interval covers 89.4% of realised prices.** The raw quantile band covers only 72.2%; the calibration step closes the gap.
- **Hour selection.** Choosing the four cheapest and four dearest hours of each day with the base forecast captures 90.2% of the perfect-foresight spread (naive: 86.3%, with TSO forecasts: 96.8%).
- **Where it is weak.** Negative-price hours (error 40.86 €/MWh over 462 hours) and weekday peak hours (35.91 against 25.70 off-peak). The base model also runs 3.12 €/MWh low on average.

| Product (base model) | Mean absolute error (€/MWh) | Naive |
|----------------------|-----------------------------|-------|
| Daily base | 23.12 | 39.29 |
| Daily peak | 31.56 | 51.69 |
| Daily off-peak | 19.71 | 32.82 |
| Weekly base | 8.79 | 21.55 |

## The market in brief

DE-LU is a single bidding zone: Germany and Luxembourg share one wholesale electricity price. All timestamps in this project are market time, Europe/Berlin (CET in winter, CEST in summer).

The day-ahead market is not open and closed like a stock exchange. It is one auction per day, every day of the year including weekends and holidays, that sets the price of every delivery period of the following day at once.

| Step | Berlin time | India, winter (CET) | India, summer (CEST) |
|------|-------------|---------------------|----------------------|
| Auction closes for bids | 12:00 | 16:30 IST | 15:30 IST |
| Prices for all of tomorrow are published | about 12:45 to 13:00 | about 17:15 to 17:30 IST | about 16:15 to 16:30 IST |
| Delivery day those prices apply to | 00:00 to 24:00 on the next day | 04:30 to 04:30 IST | 03:30 to 03:30 IST |
| Intraday trading for the same hours | continuous, around the clock, until a few minutes before delivery | | |

Two consequences shape the whole project:

1. A forecast for delivery day D has to be made by 12:00 on D-1. Anything measured or published after that moment is off limits. This is what "no look-ahead" means here, and it is tested.
2. Prices can be negative. The auction allows prices from -500 to +4,000 €/MWh, and hours with strong wind and solar output and low demand regularly clear below zero.

Since 1 October 2025 the auction clears in 15-minute steps. The target in this project is the hourly average of those prices, which is the series the regulator publishes as the hourly day-ahead price.

## How it is built

The work is organised in three phases, run in order by `python3 main.py`.

| Phase | What happens | Code | Output |
|-------|--------------|------|--------|
| **1. Data** | Download eight hourly series, align them, run quality checks, cross-check against a second source | `src/ingest.py`, `src/quality.py` | `outputs/data_qa_report.md` |
| **2. Forecast** | Build features that respect the auction deadline, refit the models for each delivery day, calibrate prediction intervals | `src/features.py`, `src/forecast.py` | `outputs/forecasts.csv`, `outputs/model_results.md` |
| **3. Products** | Roll hourly forecasts up into base and peak products, and measure how well the forecast picks cheap and dear hours | `src/curve_view.py`, `src/figures.py`, `src/dashboard.py` | `outputs/figures/`, `docs/data.js` |

### Periods at a glance

| Period | From | To | Length | Used for |
|--------|------|----|--------|----------|
| Warm-up | 1 Jan 2023 | 8 Jan 2023 | 8 days | Only fills the lagged inputs |
| First training window | 9 Jan 2023 | 2 Nov 2025 | 1,029 days | Fitting the first model |
| Calibration start-up | 3 Nov 2025 | 30 Nov 2025 | 28 days | First errors for the prediction interval |
| Test | 1 Dec 2025 | 30 Nov 2026 | 365 days | Every reported result |
| Live | 1 Dec 2026 | today | grows daily | Forecasts issued before each auction |

See it on the dashboard: [how the test was run](https://breeganzo.github.io/de-lu-power-price-forecast/#method) · [daily record](https://breeganzo.github.io/de-lu-power-price-forecast/#daily-record) · [live forecast](https://breeganzo.github.io/de-lu-power-price-forecast/#live)

<details>
<summary><b>How does the training window move?</b></summary>

The window expands. To forecast delivery day D, the models are fitted on every day from 9 January 2023 up to D-1, then asked for the 24 hours of D. For the next day the window is one day longer and the models are fitted again from scratch. Across the test period that is 365 separate fits, with the training set growing from 1,057 days for the first test day to 1,421 for the last. No day is ever part of its own training data.

</details>

<details>
<summary><b>Is new data added and the model retrained automatically?</b></summary>

Yes, every day, not once a month. The scheduled workflow downloads everything SMARD has published since the study period, adds it to the training data, fits the models again and forecasts tomorrow. So on 15 January 2027 the model has been trained on data up to 14 January 2027. Nothing is carried over from the previous day's fit.

The numbers in the Results section are different: they describe the fixed test year and only change when `python3 main.py` is run again with a later `END_DATE` in `src/config.py`.

</details>

<details>
<summary><b>What runs in the pipeline on GitHub?</b></summary>

One workflow, `.github/workflows/daily-forecast.yml`, every day at 07:30 UTC, with a slot an hour earlier and one later in case a run is skipped:

1. Install the dependencies.
2. Run the look-ahead tests. If a feature reads data from after the auction close, the run stops here.
3. Download new data, refit, forecast tomorrow, score earlier forecasts.
4. Commit `data/live/` and `docs/live.js`, which redeploys the dashboard.

</details>

### High-level view

```mermaid
flowchart TD
    S[("SMARD, Bundesnetzagentur<br/>8 hourly series for DE-LU")]

    subgraph P1["Phase 1: Data"]
        I["Download and cache<br/>data/raw"]
        Q["Quality checks and<br/>cross-check with a second source"]
        I --> Q
    end

    subgraph P2["Phase 2: Forecast"]
        F["Features known by<br/>12:00 on the day before delivery"]
        W["Walk-forward over 365 days,<br/>refit for every delivery day"]
        C["Calibrated 90% intervals"]
        F --> W --> C
    end

    subgraph P3["Phase 3: Products"]
        B["Base, peak and off-peak accuracy"]
        H["Hour-selection value"]
        B --> H
    end

    subgraph LIVE["Every morning, GitHub Actions"]
        L["Forecast tomorrow<br/>before the auction closes"]
        SC["Score earlier forecasts"]
        L --> SC
    end

    R["Reports and figures<br/>outputs/"]
    D["Dashboard<br/>docs/index.html"]

    S --> I
    Q --> F
    C --> B
    H --> R
    H --> D
    S --> L
    SC --> D
```

### Low-level view: one delivery day

For every delivery day D in the test period the same steps run, using nothing dated after the auction deadline.

```mermaid
flowchart TD
    subgraph KNOWN["Known at 12:00 on D-1"]
        K1["Day-ahead prices up to D-1<br/>(published on D-2)"]
        K2["Measured load, wind, solar, gas<br/>up to D-2"]
        K3["Calendar of day D"]
        K4["TSO forecasts for day D<br/>(second model only)"]
    end

    K1 --> FE
    K2 --> FE
    K3 --> FE
    K4 -.-> FE
    FE["build_features()<br/>26 base features, +4 TSO forecast features"]

    FE --> TR["Training set:<br/>every hour before day D"]
    TR --> M1["LightGBM, mean"]
    TR --> M2["LightGBM, 5% quantile"]
    TR --> M3["LightGBM, 95% quantile"]
    TR --> M4["Ridge regression"]

    M1 --> PR["24 hourly forecasts for day D"]
    M2 --> RAW["Raw 90% band"]
    M3 --> RAW
    ERR["Forecast errors of the<br/>previous 28 days"] --> CQR["Conformal adjustment"]
    RAW --> CQR --> BAND["Calibrated 90% band"]

    PR --> EV["evaluate()<br/>MAE, RMSE, direction,<br/>peak and off-peak, Diebold-Mariano"]
    BAND --> EV
    M4 --> EV
    NV["Seasonal naive:<br/>same hour, 7 days earlier"] --> EV
    EV --> NEXT["Move to day D+1 and refit"]
```

### Module map

```mermaid
flowchart LR
    main["main.py"] --> ingest["ingest.py<br/>fetch_smard, load_series,<br/>run_ingestion"]
    main --> quality["quality.py<br/>6 checks,<br/>check_against_reference"]
    main --> ai["ai_qa.py<br/>optional LLM step"]
    main --> features["features.py<br/>build_features, peak_mask"]
    main --> forecast["forecast.py<br/>walk_forward, conformalize,<br/>evaluate, diebold_mariano"]
    main --> curve["curve_view.py<br/>daily_products,<br/>spread_capture"]
    main --> figures["figures.py<br/>7 figures"]
    main --> dash["dashboard.py<br/>docs/data.js"]
    config["config.py"] -.-> ingest
    config -.-> forecast
    config -.-> curve
    features --> forecast
    forecast --> curve
    forecast --> figures
    curve --> dash
    tests["tests/test_no_lookahead.py"] -.-> features
    tests -.-> forecast
```

## Data

Everything comes from [SMARD](https://www.smard.de), the electricity market data platform of the Bundesnetzagentur (the German federal network regulator). SMARD republishes what the four transmission system operators report to the ENTSO-E Transparency Platform. It needs no account or key. Licence: CC BY 4.0, attribution "Bundesnetzagentur | SMARD.de".

| Series | SMARD filter | Unit |
|--------|--------------|------|
| Day-ahead price | 4169 | €/MWh |
| Realised grid load | 410 | MW |
| Realised wind generation, onshore + offshore | 4067 + 1225 | MW |
| Realised solar generation | 4068 | MW |
| Realised gas-fired generation | 4071 | MW |
| Day-ahead load forecast | 411 | MW |
| Day-ahead wind forecast, onshore + offshore | 123 + 3791 | MW |
| Day-ahead solar forecast | 125 | MW |

- **Period:** 1 January 2023 to 30 November 2026, hourly, 34,320 rows, no gaps.
- **Region:** DE-LU bidding zone.
- **Cached copy:** `data/raw/` holds the downloaded CSVs, so the pipeline reruns offline and gives the same numbers.
- **Cross-check:** load, generation and the forecasts were also downloaded separately from the ENTSO-E API for June 2024 to May 2026 (`data/reference/`). The two sources agree hour by hour with correlations of 0.999 or higher; the table is in the QA report.

### A data error worth knowing about

The first version of this project took prices from the ENTSO-E API. For DE-LU that API returns several overlapping price series (hourly and quarter-hourly products) in one response, and the parser read them as a single series. A comparison against SMARD showed that only about a third of the "hourly" prices matched the official ones, and none after October 2025. Every result from that version was computed on wrong prices and has been discarded. Prices now come from SMARD, and the mismatch is the reason the cross-check exists.

## Method

**Features.** 26 base features: calendar (hour, weekday, month, weekend, peak), prices lagged 24, 48 and 168 hours with weekly mean, spread and volatility, and measured load, wind, solar and gas lagged 48 and 168 hours with derived shares and past TSO forecast errors. Measured values are lagged 48 hours, not 24, because at 12:00 on D-1 the afternoon of D-1 has not happened yet. A second configuration adds four features: the system operators' day-ahead wind, solar and load forecasts for the delivery hour, and the residual load they imply.

**A caveat on the second configuration.** EU Regulation 543/2013 requires the load forecast before the auction but allows the wind and solar forecast to be published as late as 18:00 on D-1, and in practice the public versions do arrive after the close. That model therefore shows what forecast information of this quality is worth. It is not a pre-auction result. The base model is.

**Validation.** Expanding-window walk-forward: for each delivery day the models are refitted on all earlier days and predict the 24 hours of that day. Baselines are the seasonal naive forecast (same hour one week earlier) and a ridge regression on the same features. Significance is tested with a Diebold-Mariano test on daily loss differentials with a Newey-West variance, because hourly errors within a day are strongly correlated.

**Prediction intervals.** Two LightGBM quantile models give a raw 90% band. Conformalized quantile regression then shifts the band each day by the error quantile of the previous 28 days, all of which are known by then.

**Products.** Hourly forecasts are averaged into daily base, peak (Monday to Friday, 08:00 to 20:00) and off-peak prices and weekly baseload. The hour-selection test buys the four hours the forecast ranks cheapest each day and sells the four it ranks dearest, and reports the share of the perfect-foresight spread that this captures.

## Run it

```bash
git clone https://github.com/Breeganzo/de-lu-power-price-forecast.git
cd de-lu-power-price-forecast
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

On macOS, LightGBM needs the OpenMP runtime: `brew install libomp`. On Windows use `py -3.13 -m venv venv` and `venv\Scripts\activate`. Python 3.11 or newer.

### 1. Get the data

The repository already contains the downloaded data, so this step is optional.

```bash
python3 -m src.ingest              # use the files in data/raw, download anything missing
python3 -m src.ingest --refresh    # delete data/raw and download everything again from SMARD
```

No key or account is needed. To change the period, edit `START_DATE` and `END_DATE` in `src/config.py` and run the refresh.

| Folder | Contents | In git |
|--------|----------|--------|
| `data/raw/` | One CSV per series as downloaded: `smard_<series>.csv`, columns `timestamp` (Berlin time with offset) and the value | yes |
| `data/reference/` | The separate ENTSO-E API download used for the cross-check | yes |
| `data/processed/` | The aligned hourly table `de_lu_hourly.parquet`, rebuilt on every run | no |
| `data/live/` | Hours published since the study period (`recent_hourly.csv`) and every live forecast issued (`forecasts.csv`) | yes |

### 2. Run the study

```bash
python3 main.py
```

Runs all three phases on the data in `data/raw/` and rewrites `outputs/`, `logs/pipeline.log` and `docs/data.js`. It refits about 2,400 models and takes about 35 minutes on an 8-core laptop. Lower `TEST_DAYS` in `src/config.py` for a quicker pass.

### 3. Check the look-ahead rules

```bash
python3 -m pytest
```

### 4. Open the dashboard

```bash
python3 -m http.server 8000 --directory docs
```

Then open http://localhost:8000. Opening `docs/index.html` directly in a browser also works.

## Daily live forecast

A backtest can always be suspected of hindsight. A forecast that is committed to a public repository before the auction closes cannot.

```bash
python3 -m src.live
```

Each run downloads the hours published since the study period, fits the models on everything known, forecasts the 24 hours of tomorrow, appends the forecast to `data/live/forecasts.csv` with the time it was issued, scores every earlier forecast whose prices have since been published, and rewrites `docs/live.js` for the dashboard.

The workflow in `.github/workflows/daily-forecast.yml` runs this six times every morning, at 17 minutes past each hour from 04:17 to 09:17 UTC, and commits the result. The first run that succeeds issues the forecast; the others find it on file and change nothing. The slots are many and early because GitHub starts scheduled runs late, sometimes by hours: on 31 December 2026 a run due by 08:45 UTC started at 15:36 UTC, after the close. A forecast is never overwritten, and one issued after the close is flagged and left out of the track record.

To start a run by hand:

```bash
gh workflow run daily-forecast.yml -R Breeganzo/de-lu-power-price-forecast
```

The live run uses only inputs that are already published. SMARD posts measured wind and solar output about three days late, later than the system operators' own publication, so on a given morning up to seven of the 26 base features can be missing; the live model is then fitted without them. The year-long study assumes measured data is available two days after the fact, which is what the transparency regulation requires of the operators.

## Dashboard

`docs/index.html` is a static page that reads `docs/data.js` (rewritten by `main.py`) and `docs/live.js` (rewritten by the daily run). It shows the live forecast for tomorrow and its track record, the year of out-of-sample forecasts against realised prices with their interval, errors by model, hour and month, feature importance, product-level accuracy, and a market clock with Berlin and India time.

Two sections answer the questions a reader asks first:

- **How the test was run** shows the timeline: the first training window (9 January 2023 to 2 November 2025, 1,029 days), the 28 days that start up the interval calibration, and the 365 test days. The training window grows by one day at every step.
- **Daily record** lists every delivery day in the selected period with the realised and forecast average price, the error of that average and its sign, the hourly error against the naive benchmark, the share of hours where the direction of the price move was called correctly, and the share of hours inside the 90% interval.

Three sections are interactive and are computed in the browser from the same data:

- **Try it: a battery steered by the forecast.** Choose the hours of storage and the round-trip efficiency. A 1 MW battery then buys in the hours the forecast ranks cheapest and sells in the dearest, every day of the test year, settled at realised prices, next to the same battery steered by last week's prices and by hindsight. With four hours and no losses it reproduces the hour-selection table.
- **Wind, solar and the price.** The average daily price by the share of demand that wind and solar covered, for all years or one. On the greenest days power is several times cheaper.
- **When prices go negative.** The hours of the test year that cleared below zero, by hour of day. They cluster around the solar peak, which is where storage and flexible demand earn their place.

## Project structure

```
main.py                     runs the three phases
src/
  config.py                 dates, series, model and validation settings
  ingest.py                 Phase 1: download and cache SMARD series
  quality.py                Phase 1: quality checks and source cross-check
  features.py               Phase 2: features and the auction-deadline rules
  forecast.py               Phase 2: walk-forward, intervals, metrics, reports
  curve_view.py             Phase 3: products and hour selection
  figures.py                Phase 3: figures
  dashboard.py              Phase 3: data file for the dashboard
  live.py                   daily live forecast and its track record
  ai_qa.py                  optional language-model step
tests/test_no_lookahead.py  checks that no feature uses post-auction data
.github/workflows/          the scheduled daily forecast
data/raw/                   cached SMARD downloads
data/reference/             separate ENTSO-E API download used for the cross-check
data/live/                  recent hours and every live forecast issued
outputs/                    reports, forecasts.csv, figures
docs/                       dashboard and report
logs/pipeline.log           log of the last full run
```

## Future scope

The ridge comparison shows that the limit here is information, not model size. Each extension below adds information or moves the evaluation closer to a real decision. They are listed in the order I would do them.

| Step | Why it matters | What it needs |
|------|----------------|---------------|
| Weather forecasts available before the auction | The operator forecasts halve the error but arrive too late. A numerical weather forecast issued the evening before gives the same kind of signal in time. | Archived forecast runs (for example ICON from DWD open data, or ECMWF open data), stored with their issue time so the look-ahead tests can cover them. |
| Gas and carbon prices | They set the marginal cost of the thermal plants that often set the power price. Gas-fired output is only a proxy. | Daily settlement prices for TTF or THE gas and EU emission allowances. These are licensed exchange data, so this needs a data subscription or a published free series. |
| Neighbouring zones and cross-border flows | DE-LU is coupled with its neighbours, and imports and exports move the price. | ENTSO-E Transparency Platform access (free API token) for prices, flows and transfer capacities of adjacent zones. |
| Plant outages | Planned and forced outages shift the supply curve. | The ENTSO-E unavailability feed or the EEX transparency data, parsed into available capacity per fuel. |
| Quarter-hour forecasts | The auction has cleared in 15-minute steps since October 2025, and batteries earn money on that shape. | A full year of 15-minute prices (available from October 2026), then the same pipeline at higher resolution. |
| Probabilistic evaluation | The interval is checked for coverage only. A full distribution allows pinball loss and CRPS, and risk measures for a position. | More quantiles per fit, about five times the computing time of the current study. |
| Storage dispatch | The hour-selection test ignores efficiency, state of charge and cycling limits. | A small linear programme for a battery, run on the forecast and settled at realised prices. |
| Other zones and a longer test | One zone and one year cannot show how general the results are. | The same code on other SMARD or ENTSO-E zones, and more years as they accrue. |
| Carbon intensity | For environmental finance, the emissions of the marginal plant matter as much as its price. | Generation by fuel (already on SMARD) with emission factors, to forecast hourly carbon intensity next to the price. |

The live forecast itself is the longest-running experiment: every day adds one scored forecast, and after a few months the live record can be compared with the backtest.

## Optional language-model step

With a `GROQ_API_KEY` in `.env`, a hosted model proposes extra data validation rules, which the pipeline runs itself in a restricted namespace, and writes short notes on the feature importances and metrics. Every prompt and answer is logged to `logs/ai_run.jsonl`. No number in the reports comes from the model, and the committed outputs were produced without it.

## What this does not claim

- **No trading profit.** The data has no forward or futures prices, so there is nothing to mark a position against. An earlier version reported a profit backtest that used the realised price to decide the trade; it has been removed.
- **No intraday or balancing view.** The target is the day-ahead auction price only.
- **No fuel or carbon prices, no cross-border flows, no outage data.** Gas-fired output stands in for the fuel-price regime. Adding TTF gas and EUA carbon prices is the obvious next step.
- **One market.** The method carries over to other bidding zones available on SMARD or ENTSO-E, but only DE-LU is evaluated.
