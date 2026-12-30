# Model Results

Test period: 2025-12-01 to 2026-11-30 (365 delivery days, 8760 hours). Every forecast is out of sample: the models are refitted for each delivery day on all earlier days.

## Model comparison

| Model | Features | MAE (€/MWh) | RMSE | 95th pct. abs. error | MAE vs naive |
|-------|----------|-------------|------|----------------------|--------------|
| Seasonal naive (same hour last week) | - | 43.68 | 66.59 | 139.83 | baseline |
| Ridge regression | 26 base | 30.48 | 43.62 | 87.50 | -30.2% |
| LightGBM, base features | 26 base | 29.35 | 43.16 | 84.20 | -32.8% |
| LightGBM, base + TSO forecasts | 30 | 16.92 | 26.82 | 48.94 | -61.3% |

Base features use only prices up to D-1 and measured fundamentals up to D-2, so they are available before the 12:00 auction on D-1. The TSO forecast model adds the system operators' day-ahead wind, solar and load forecasts for the delivery day. Their official publication deadline for wind and solar is 18:00 on D-1, after the auction, so that row shows what forecast information of this quality is worth, not a strictly pre-auction result.

## Validation of the base model

| Metric | Value | Meaning |
|--------|-------|---------|
| Relative MAE | 0.67 | MAE divided by the naive MAE; below 1 beats the baseline |
| Mean bias | -3.12 €/MWh | Forecast minus actual, averaged |
| Direction accuracy | 65.3% | Price above or below the same hour yesterday, called correctly |
| Interval coverage | 89.4% | Actual price inside the 90% band (raw quantile band: 72.2%) |
| Average interval width | 118.9 €/MWh | |
| MAE, peak hours | 35.91 €/MWh | Monday to Friday, 08:00-20:00 |
| MAE, off-peak hours | 25.70 €/MWh | |
| MAE, calm days | 25.69 €/MWh | Days with below-median price spread |
| MAE, volatile days | 33.02 €/MWh | Days with above-median price spread |
| MAE, negative-price hours | 40.86 €/MWh | 462 hours with a price below zero |
| MAE, other hours | 28.71 €/MWh | |
| Diebold-Mariano vs naive | 6.17 (p < 0.001) | Daily absolute-error differential, Newey-West variance, one-sided |
| Diebold-Mariano, TSO model vs base | 11.25 (p < 0.001) | Same test, TSO forecast model against the base model |

The same metrics for the TSO forecast model: direction accuracy 81.7%, interval coverage 89.1% at an average width of 77.5 €/MWh, peak MAE 20.79, off-peak MAE 14.77, negative-price hours MAE 25.69 €/MWh.

## Prediction intervals

The 90% band comes from two LightGBM quantile models (0.05 and 0.95), adjusted each day by conformalized quantile regression on the previous 28 days of out-of-sample errors. Those days lie before the delivery day, so the test period never tunes its own intervals.

## Feature importance, base model

Share of the total loss reduction (gain) in the model fitted for the last test day.

| Rank | Feature | Gain share | What it carries |
|------|---------|-----------|-----------------|
| 1 | price_lag_24h | 53.4% | Price of the same hour yesterday |
| 2 | price_lag_168h | 6.7% | Price of the same hour last week |
| 3 | price_lag_48h | 5.9% | Price of the same hour two days ago |
| 4 | dow | 4.6% | Weekday pattern of industrial and commercial demand |
| 5 | price_7d_mean | 3.9% | Price level of the past week |
| 6 | price_7d_std | 2.9% | Price volatility of the past week |
| 7 | gas_lag_168h | 2.7% | Gas-fired output last week |
| 8 | wind_7d_mean | 2.5% | Wind regime of the past week |
| 9 | price_spread_24_168 | 2.0% | Yesterday against last week: is the price level moving? |
| 10 | load_24h_mean | 1.9% | Average demand over the latest fully measured day |

## Feature importance, TSO forecast model

| Rank | Feature | Gain share | What it carries |
|------|---------|-----------|-----------------|
| 1 | residual_load_forecast | 41.5% | Forecast demand left for dispatchable plants after wind and solar |
| 2 | price_lag_24h | 22.7% | Price of the same hour yesterday |
| 3 | price_lag_48h | 7.8% | Price of the same hour two days ago |
| 4 | price_lag_168h | 5.4% | Price of the same hour last week |
| 5 | wind_forecast_da | 4.6% | TSO wind forecast for the delivery hour |

# Products and hour selection

## Accuracy at product level

Hourly forecasts averaged into the daily base (all hours), peak (Monday to Friday, 08:00-20:00) and off-peak products, and into weekly baseload over the 52 complete weeks of the test period. The weekly figure averages seven successive day-ahead forecasts; it is not a week-ahead forecast.

| Model | Day base MAE | Day peak MAE | Day off-peak MAE | Day base bias | Week base MAE |
|-------|--------------|--------------|------------------|---------------|---------------|
| Seasonal naive | 39.29 | 51.69 | 32.82 | -2.38 | 21.55 |
| LightGBM, base features | 23.12 | 31.56 | 19.71 | -3.13 | 8.79 |
| LightGBM, base + TSO forecasts | 12.26 | 16.92 | 10.98 | -5.66 | 7.78 |

All values in €/MWh. Bias is forecast minus actual.

## Choosing hours with the forecast

Each day, buy the 4 hours the forecast ranks cheapest and sell the 4 it ranks dearest, one MWh per hour, at the realised day-ahead prices. With perfect foresight this spread averages 125.57 €/MWh over the test period.

| Hours chosen with | Realised spread (€/MWh) | Share of perfect foresight |
|-------------------|-------------------------|----------------------------|
| Seasonal naive | 108.34 | 86.3% |
| LightGBM, base features | 113.21 | 90.2% |
| LightGBM, base + TSO forecasts | 121.50 | 96.8% |

This ignores storage losses, power and energy limits beyond the hour count, and any effect of the asset's own bids on the price. It measures how well the forecast orders the hours of a day, which is what scheduling a flexible asset in the day-ahead auction depends on.

## What is not claimed

- No trading profit. The data has no forward or futures prices, so there is nothing to mark a position against.
- No intraday or balancing view. The target is the day-ahead auction price only.
- Since 1 October 2025 the auction clears in 15-minute steps. The target here is the hourly average of those prices.
