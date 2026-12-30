---
title: "Forecasting Day-Ahead Electricity Prices in the German-Luxembourg Bidding Zone"
subtitle: "A leakage-controlled walk-forward study with calibrated prediction intervals"
author: "Anthony Breeganzo Thomas"
date: "December 2026"
geometry: margin=2.5cm
fontsize: 11pt
linestretch: 1.15
numbersections: true
toc: true
colorlinks: true
---

\newpage

# Abstract {-}

This report forecasts hourly day-ahead electricity prices for the German-Luxembourg bidding zone and evaluates the forecasts over a full year of out-of-sample delivery days (1 December 2025 to 30 November 2026), using 34,320 hours of public data from January 2023 onward.

Every model input is restricted to information available when the auction closes at 12:00 on the day before delivery, and that restriction is enforced by automated tests. A gradient-boosted tree model on 26 such features has a mean absolute error of 29.35 €/MWh, 32.8% below the seasonal naive benchmark (43.68 €/MWh), a difference that is statistically significant. A ridge regression on the same features reaches 30.48 €/MWh, so most of the improvement comes from the features and little from the choice of model. Adding the system operators' forecasts of wind, solar and load for the delivery day lowers the error to 16.92 €/MWh, but those forecasts are not reliably public before the auction, so that figure measures the value of forecast information and is not a pre-auction result.

Prediction intervals built with conformalized quantile regression cover 89.4% of realised prices against a 90% target, where the uncorrected quantile band covers 72.2%. Used to choose the four cheapest and four dearest hours of each day, the pre-auction forecast captures 90.2% of the spread available with perfect foresight. The model is weakest in negative-price hours and weekday peak hours. The project also issues a live forecast every morning before the auction closes and records it publicly, so that its track record cannot be produced with hindsight.

*Technical report on an independent project. Code, data and every figure in this report are reproducible from the repository with one command.*

\newpage

# Introduction

Electricity cannot be stored cheaply at scale, so its price is set hour by hour by the balance of supply and demand. In Germany that balance now depends heavily on the weather. Wind and solar plants have close to zero marginal cost, so when they produce a lot they push expensive gas and coal plants out of the market and the price falls, sometimes below zero. When they produce little, thermal plants set the price and it rises. The result is one of the most volatile wholesale prices of any major commodity.

Most of this power is traded a day in advance. A single auction each day fixes the price for every delivery period of the following day. Anyone who has to decide before that auction, a generator scheduling a plant, a battery operator choosing when to charge, a retailer hedging demand, needs a forecast of tomorrow's prices and an honest statement of how wrong it may be.

This report builds and evaluates such a forecast for the German-Luxembourg bidding zone (DE-LU). It has three aims:

1. To forecast the hourly day-ahead price using only information that exists when the auction closes, and to enforce that rule mechanically.
2. To attach prediction intervals whose stated coverage holds out of sample.
3. To judge the forecast by what it is used for: the prices of traded products, and the choice of cheap and expensive hours.

The emphasis is on validity. Electricity price forecasting has many ways to produce results that look better than they are: features that use data published after the decision, intervals tuned on the test period, significance tests that ignore correlated errors, and profit figures computed against prices that could never have been traded. An earlier version of this project made several of these mistakes, including a data error that invalidated its results. Sections 3.3 and 6.3 describe them, because how they were found is part of the work.

# The market

## The bidding zone

Germany and Luxembourg form one bidding zone. Within it there is a single wholesale price per delivery period, whatever the location of the plant or the consumer. Market time is Central European Time (CET, UTC+1) in winter and Central European Summer Time (CEST, UTC+2) in summer. All times in this report are market time.

## The day-ahead auction

The day-ahead market is a single daily auction run within the European Single Day-Ahead Coupling. It takes place every day of the year, including weekends and public holidays.

| Step | Market time | India (IST), winter | India (IST), summer |
|------|-------------|---------------------|---------------------|
| Order books close | 12:00 on D-1 | 16:30 | 15:30 |
| Prices for all of day D published | about 12:45 to 13:00 on D-1 | about 17:15 to 17:30 | about 16:15 to 16:30 |
| Delivery | 00:00 to 24:00 on day D | 04:30 to 04:30 | 03:30 to 03:30 |

The auction is a uniform-price auction: all accepted bids for a delivery period receive the same clearing price. Prices are bounded between -500 and +4,000 €/MWh. Until 30 September 2025 the delivery period was one hour. From delivery day 1 October 2025 it is 15 minutes, and the hourly price published by the regulator is the average of the four quarter-hour prices. This report forecasts that hourly price throughout.

After the auction, the same delivery periods trade continuously on the intraday market, around the clock, until a few minutes before delivery. The intraday and balancing markets are outside the scope of this report.

## What the timing implies for a forecast

A forecast for delivery day D must be made by 12:00 on D-1. At that moment:

- day-ahead prices are known up to and including day D-1, because those were published at midday on D-2;
- measured load and generation are known only up to the late morning of D-1, so the last complete day of measurements is D-2;
- the calendar of day D is known;
- forecasts of load, wind and solar for day D exist, but the public ones are not all guaranteed to be published in time (Section 4.1).

A feature that uses the measured wind output of 18:00 on D-1 to predict 18:00 on D looks like a harmless 24-hour lag. It is a leak: that measurement does not exist yet when the bid is submitted.

# Data

## Source

All data comes from SMARD, the electricity market data platform of the Bundesnetzagentur, the German federal network regulator. SMARD republishes the figures that the four transmission system operators report to the ENTSO-E Transparency Platform, and it is openly accessible without registration under a CC BY 4.0 licence.

| Series | SMARD filter | Unit |
|--------|--------------|------|
| Day-ahead price | 4169 | €/MWh |
| Realised grid load | 410 | MW |
| Realised wind generation, onshore and offshore | 4067, 1225 | MW |
| Realised solar generation | 4068 | MW |
| Realised gas-fired generation | 4071 | MW |
| Day-ahead load forecast | 411 | MW |
| Day-ahead wind forecast, onshore and offshore | 123, 3791 | MW |
| Day-ahead solar forecast | 125 | MW |

The sample runs from 1 January 2023 to 30 November 2026 at hourly resolution: 34,320 hours, with no missing hour in the price or in any measured series.

## Quality checks

Six automated checks run on every load of the data: missing values per column, duplicate timestamps, physical bounds, presence of the daylight-saving transitions (a 23-hour day each spring and a 25-hour day each autumn, which confirms the time-zone handling), coverage, and gaps. A second set of rule checks covers price limits and physical plausibility such as near-zero solar output at night. The full report is `outputs/data_qa_report.md`.

Over the sample the price averaged 96 €/MWh and ranged from -500.00 to 936.28 €/MWh. It was negative in 1,793 hours, 5.2% of the sample. Wind output averaged 15.8 GW and solar 8.1 GW against an average load of 53.5 GW.

Negative prices are kept as they are. They are real market outcomes, not errors, and removing or clipping them would hide the hours that are hardest to forecast.

## Cross-check and a discarded dataset

The first version of this project downloaded its data from the ENTSO-E Transparency Platform API. For DE-LU, the price document of that API returns several overlapping time series in one response, with hourly and quarter-hourly resolution. The parser treated them as one series. The resulting "hourly" price column was a mixture of different products.

This was found by comparing it with the SMARD price series. Only 32% of the hours matched, the mean absolute difference was 13 €/MWh, and from October 2025 onward, which included the entire test period of that version, no hour matched at all. All results computed on that price series were discarded.

The other series from the ENTSO-E download were unaffected. They are kept in `data/reference/` and compared hour by hour with the SMARD series over the 17,520 hours they share. Correlations are 0.999 or higher for every series, and the small differences in measured load, wind and solar are consistent with later revisions by the system operators.

Two practical lessons follow. A series that passes every range and completeness check can still be the wrong series, and the only defence is comparison with an independent source. And the simpler source was the better one.

# Method

## Features

The 26 base features fall into three groups.

*Calendar (5).* Hour of day, day of week, month, a weekend flag and a peak-hour flag (Monday to Friday, 08:00 to 20:00).

*Prices (6).* The price 24, 48 and 168 hours earlier; the mean and standard deviation of the price over the week ending 24 hours earlier; and the difference between the 24-hour and 168-hour lags.

*Measured fundamentals (15).* Load, wind, solar and gas-fired output 48 and 168 hours earlier; the mean wind output over the week ending 48 hours earlier; mean load over the day ending 48 hours earlier; wind and total renewable output as shares of load 48 hours earlier; and the error of the system operators' wind, solar and load forecasts 48 hours earlier.

Measured quantities are lagged by 48 hours, not 24, for the reason given in Section 2.3. Gas-fired output is included as a proxy for how deep into the merit order the system is running, since the dataset has no fuel prices.

A second configuration adds four *forecast features*: the system operators' day-ahead forecasts of wind, solar and load for the delivery hour, and the residual load they imply (load minus wind minus solar). Regulation (EU) No 543/2013 requires the load forecast to be published before the day-ahead gate closure, but allows the wind and solar forecast to be published as late as 18:00 on D-1. The second configuration is therefore not a strictly pre-auction model. It measures what forecast information of this quality is worth, and stands in for the proprietary weather-based forecasts that market participants hold at midday.

The deadline rules are enforced by tests. One test overwrites every measurement and forecast dated from 12:00 on D-1 onward, and every price from day D onward, with an absurd value, rebuilds the features, and asserts that the base features of day D are unchanged.

## Models

- **Seasonal naive.** The price of the same hour one week earlier. This is the standard benchmark in the literature and is hard to beat in calm periods.
- **Ridge regression** on the standardised base features, as a linear reference.
- **LightGBM**, a gradient-boosted tree ensemble, on the base features: 500 trees, learning rate 0.05, depth up to 6. Hyperparameters were fixed in advance and not tuned on the test period.
- **LightGBM** on the base features plus the four forecast features.

## Validation

Validation is an expanding-window walk-forward. For each delivery day the models are fitted on every earlier hour in the sample and predict the 24 hours of that day; the window then grows by one day. The test period is the last 365 delivery days, so every season is covered once. The first forecast is made with almost three years of history.

Accuracy is reported as mean absolute error (MAE), root mean squared error (RMSE), the 95th percentile of the absolute error, and relative MAE (the model's MAE divided by that of the seasonal naive forecast). Errors are also broken down by peak and off-peak hours, by calm and volatile days, and by negative-price hours.

Whether a difference in accuracy is statistically meaningful is tested with the Diebold-Mariano test. Hourly day-ahead errors are strongly correlated within a day, because all 24 forecasts are made at once from the same information, so the loss differential is first averaged per delivery day and its variance is estimated with a Newey-West correction over seven days.

## Prediction intervals

Two further LightGBM models are fitted with the quantile loss at the 5% and 95% levels, giving a raw 90% band. Such bands are usually too narrow out of sample. They are corrected with conformalized quantile regression: for each delivery day, the conformity score (how far the realised price fell outside the raw band, negative if inside) is collected over the previous 28 days of out-of-sample forecasts, and the band is widened or narrowed by the appropriate empirical quantile of those scores.

The calibration window always lies before the delivery day, so the test period never tunes its own intervals. The 28 days before the test period are forecast for this purpose only and are not part of the reported results.

## From hours to products and decisions

Power is traded in standard products. The hourly forecasts are averaged into the daily base (all hours), peak (Monday to Friday, 08:00 to 20:00) and off-peak prices, and into weekly baseload, and compared with the realised product prices.

The economic value of a forecast often lies in the ordering of hours, not their level. A flexible asset must choose its cheap and expensive hours before the auction. The hour-selection test buys one MWh in each of the four hours of a day that the forecast ranks cheapest and sells one MWh in each of the four it ranks dearest, at realised prices, and reports the average spread earned as a share of the spread available with perfect foresight. It ignores storage losses and assumes the asset is too small to move the price.

No profit-and-loss backtest against forward prices is reported. The dataset contains no forward or futures quotes, and a synthetic proxy would produce figures without meaning.

# Results

All results refer to the test period, 1 December 2025 to 30 November 2026: 365 delivery days and 8,760 hours, each forecast out of sample.

## Accuracy

| Model | MAE (€/MWh) | RMSE | 95th pct. abs. error | MAE against naive |
|-------|-------------|------|----------------------|-------------------|
| Seasonal naive | 43.68 | 66.59 | 139.83 | baseline |
| Ridge regression, base features | 30.48 | 43.62 | 87.50 | -30.2% |
| LightGBM, base features | 29.35 | 43.16 | 84.20 | -32.8% |
| LightGBM, base and forecast features | 16.92 | 26.82 | 48.94 | -61.3% |

The base LightGBM model reduces the mean absolute error by about a third against the naive benchmark, a relative MAE of 0.67. The Diebold-Mariano statistic on daily losses is 6.17 (p < 0.001), so the improvement is not an artefact of a few days.

Two comparisons in the table matter more than the headline.

First, LightGBM beats ridge regression by only 1.13 €/MWh, or 3.7%. The gain over the naive benchmark comes almost entirely from the information in the features. A linear model captures nearly all of it, and the non-linear model adds little. This is a useful negative result: effort spent on a more elaborate model class would be poorly rewarded here.

Second, the four forecast features lower the error by a further 42%, from 29.35 to 16.92 €/MWh (Diebold-Mariano statistic 11.25 against the base model). What tomorrow's weather will do to supply is worth more than every lagged feature combined. Section 6.1 discusses why this figure should not be read as a pre-auction result.

![Forecast and realised price over the last two weeks of the test period, with the 90% interval of the base model.](../outputs/figures/forecast_vs_actual.png){width=100%}

## Where the errors are

| Slice of the test period (base model) | MAE (€/MWh) |
|---------------------------------------|-------------|
| Weekday peak hours (08:00 to 20:00) | 35.91 |
| Off-peak hours | 25.70 |
| Days with below-median price spread | 25.69 |
| Days with above-median price spread | 33.02 |
| Negative-price hours (462 hours) | 40.86 |
| All other hours | 28.71 |

The model is weakest exactly where prices are most extreme. Negative prices occur when wind and solar output is high relative to demand, and a model that only sees the weather of two days ago cannot know that tomorrow will be such a day. With the forecast features the error in negative-price hours falls to 25.69 €/MWh.

The base model's mean bias is -3.12 €/MWh: on average it forecasts slightly low. It calls the direction of the price relative to the same hour of the previous day correctly 65.3% of the time; with the forecast features this rises to 81.7%.

![Mean absolute error of the base model by hour of day and weekday.](../outputs/figures/hourly_error_heatmap.png){width=62%}

## Prediction intervals

| | Coverage of the 90% band | Average width (€/MWh) |
|---|--------------------------|-----------------------|
| Base model, raw quantile band | 72.2% | |
| Base model, after conformal adjustment | 89.4% | 118.9 |
| Model with forecast features, after adjustment | 89.1% | 77.5 |

The raw quantile band is far too narrow: it contains the realised price in 72% of hours instead of 90%. The conformal adjustment, which uses only earlier forecast errors, brings coverage to within one percentage point of the target. The band of the base model is wide, about 119 €/MWh on average, which is an honest statement of how uncertain a price forecast without weather information is. Better information narrows the band by a third at the same coverage.

## Products

| Model | Day base | Day peak | Day off-peak | Week base |
|-------|----------|----------|--------------|-----------|
| Seasonal naive | 39.29 | 51.69 | 32.82 | 21.55 |
| LightGBM, base features | 23.12 | 31.56 | 19.71 | 8.79 |
| LightGBM, base and forecast features | 12.26 | 16.92 | 10.98 | 7.78 |

Mean absolute error in €/MWh. Errors partly cancel when hours are averaged, so product-level errors are smaller than hourly ones. At weekly level the base model is nearly as accurate as the model with forecast features (8.79 against 7.78 €/MWh): weather information matters for the shape within a day and the level of a single day, much less for the average level of a week.

## Choosing hours

With perfect foresight, buying the four cheapest hours and selling the four dearest hours of each day earns an average spread of 125.57 €/MWh over the test period.

| Hours chosen with | Realised spread (€/MWh) | Share of perfect foresight |
|-------------------|-------------------------|----------------------------|
| Seasonal naive | 108.34 | 86.3% |
| LightGBM, base features | 113.21 | 90.2% |
| LightGBM, base and forecast features | 121.50 | 96.8% |

The naive forecast already captures 86% of the available spread, because the daily price shape, a midday trough from solar output and an evening peak, repeats from week to week. The base model adds four percentage points. For a decision that depends only on the ordering of hours, a simple forecast is therefore much closer to optimal than its error in €/MWh suggests, and the remaining value lies in weather information.

## What drives the forecast

In the base model, the price of the same hour on the previous day accounts for 53% of the total loss reduction, and price features together for about three quarters. Day of week, gas-fired output a week earlier and the wind level of the past week follow. In the model with forecast features, forecast residual load alone accounts for 42%, ahead of the previous day's price at 23%. This matches the economics: residual load is what dispatchable plants have to cover, and it determines which plant sets the price.

![SHAP values of the final base model over the last seven days of the sample.](../outputs/figures/shap_summary.png){width=75%}

# Discussion

## The forecast features are not available in time

The most accurate model in this report uses forecasts of wind, solar and load for the delivery day. The regulation only requires the wind and solar forecast to be public by 18:00 on the day before delivery, six hours after the auction closes. This is not a theoretical concern. When the live forecast of this project was first run, at 14:14 market time, two hours after the auction for the next day had closed, the load forecast for the next day was published but the wind and solar forecasts were not.

Market participants do have such forecasts before the auction, from commercial weather providers and their own models. The result with forecast features is therefore a reasonable estimate of what a participant with good weather forecasts could achieve. It is not something that can be reproduced before the auction from public data, and the report does not present it as such. Much of the published work in this field uses these series as inputs without discussing when they become available.

## Model class against information

The comparison of ridge regression and LightGBM suggests that for this problem the binding constraint is information and not model capacity. This is consistent with the benchmark study of Lago et al. (2021), in which well-specified linear models remain competitive with deep networks. The practical conclusion is that the next improvement should come from new inputs: gas and carbon prices, cross-border flows, plant outages and, above all, pre-auction weather forecasts.

## Errors in the earlier version of this work

An earlier version of this project reported stronger and less trustworthy results. Its errors are listed because they are common and each has a specific remedy.

1. *Wrong prices.* The price series mixed hourly and quarter-hourly products (Section 3.3). Remedy: cross-check every series against an independent source.
2. *Look-ahead in lagged measurements.* Load and generation were lagged by 24 hours, which for delivery hours after midday uses measurements that do not exist at the time of the auction. Remedy: lag measured quantities by 48 hours, and test the rule.
3. *Intervals tuned on the test period.* The first 30% of the test period was used to calibrate the intervals, and coverage was then reported over the whole period. Remedy: calibrate each day on earlier days only.
4. *A significance test that ignored correlation.* The Diebold-Mariano statistic was computed on hourly errors as if they were independent. Remedy: aggregate by day and use a Newey-West variance.
5. *A profit backtest without tradable prices.* Signals were triggered by comparing the forecast with the realised price of the same hour, and profit was measured against a smoothed average of realised prices standing in for a forward price. The resulting Sharpe ratio above 12 was an artefact. Remedy: remove it, and report only what the data supports.

## The live forecast

A backtest, however carefully built, can be suspected of hindsight. The repository therefore runs a scheduled job every morning at 07:30 UTC, before the auction closes at 12:00 market time. It downloads the hours published since the end of the study period, forecasts the next delivery day, and commits the forecast with the time it was issued. A forecast is never overwritten, and one issued after the close is flagged and excluded from the record. Earlier forecasts are scored as soon as their prices are published.

The live run also exposes a difference between assumption and practice. The study assumes that measured wind and solar output is available two days after the fact, in line with the publication duties of the system operators. The public mirror used here posts those series about three days late. The live model is therefore fitted each morning on the inputs that are actually published, which can be as few as 19 of the 26 base features. Its accuracy over time will show what that costs.

# Limitations and further work

- **No fuel or carbon prices.** Gas-fired output is only a proxy for the marginal cost of thermal plants. Adding front-month gas and emission allowance prices is the most direct extension.
- **No cross-border information.** DE-LU is coupled with its neighbours, and flows and prices in adjacent zones carry information that is ignored here.
- **Hourly target.** Since October 2025 the auction clears in 15-minute steps. Forecasting the quarter-hour shape within each hour is a separate and increasingly relevant problem, particularly for batteries.
- **Fixed hyperparameters.** The model settings were chosen in advance and not tuned. Tuning inside the walk-forward loop might help a little; the ridge comparison suggests the gain would be small.
- **One year, one zone.** The test period covers every season once. A longer test, and the same method applied to other bidding zones, would show how far the conclusions generalise.
- **Hour selection is idealised.** The test ignores storage losses, state-of-charge limits and price impact. A proper storage dispatch model would be the natural next step towards valuing flexibility.

# Conclusion

A day-ahead price forecast for the German-Luxembourg zone that uses only information available before the auction reduces the error of the standard benchmark by about a third, with prediction intervals that hold their stated coverage out of sample. Nearly all of that improvement comes from a small set of lagged price and fundamental features, and a linear model captures most of it. Forecasts of the next day's wind, solar and load are worth more than everything else combined, but in public form they arrive after the auction has closed.

The more general lesson of the project is methodological. Each of the errors corrected along the way made the results look better than they were, and none was visible in the output. They were found by checking the data against a second source, by asking of every input when it actually becomes available, and by testing those answers in code.

# References {-}

Bundesnetzagentur. *SMARD: Strommarktdaten.* https://www.smard.de. Data licensed under CC BY 4.0.

Commission Regulation (EU) No 543/2013 of 14 June 2013 on submission and publication of data in electricity markets. *Official Journal of the European Union*, L 163.

Diebold, F. X. and Mariano, R. S. (1995). Comparing predictive accuracy. *Journal of Business and Economic Statistics*, 13(3), 253-263.

Ke, G., Meng, Q., Finley, T., Wang, T., Chen, W., Ma, W., Ye, Q. and Liu, T.-Y. (2017). LightGBM: A highly efficient gradient boosting decision tree. *Advances in Neural Information Processing Systems*, 30.

Lago, J., Marcjasz, G., De Schutter, B. and Weron, R. (2021). Forecasting day-ahead electricity prices: A review of state-of-the-art algorithms, best practices and an open-access benchmark. *Applied Energy*, 293, 116983.

Lundberg, S. M. and Lee, S.-I. (2017). A unified approach to interpreting model predictions. *Advances in Neural Information Processing Systems*, 30.

Newey, W. K. and West, K. D. (1987). A simple, positive semi-definite, heteroskedasticity and autocorrelation consistent covariance matrix. *Econometrica*, 55(3), 703-708.

Romano, Y., Patterson, E. and Candès, E. (2019). Conformalized quantile regression. *Advances in Neural Information Processing Systems*, 32.

Weron, R. (2014). Electricity price forecasting: A review of the state-of-the-art with a look into the future. *International Journal of Forecasting*, 30(4), 1030-1081.

