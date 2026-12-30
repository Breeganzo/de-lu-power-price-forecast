# Data Quality Report

**Market:** DE-LU (Germany/Luxembourg)
**Source:** SMARD, Bundesnetzagentur (prices, load, generation, day-ahead forecasts)
**Generated:** 2026-12-30 18:30

## Summary Statistics

| Column | Count | Mean | Std | Min | 25% | 50% | 75% | Max |
|--------|-------|------|-----|-----|-----|-----|-----|-----|
| price_eur_mwh | 34320 | 96.4 | 60.9 | -500.0 | 68.2 | 95.2 | 123.4 | 936.3 |
| load_mw | 34320 | 53512.5 | 9228.7 | 31278.2 | 45937.1 | 53565.3 | 60260.4 | 79007.6 |
| wind_mw | 34320 | 15788.9 | 11170.2 | 47.0 | 6574.4 | 13261.4 | 22882.1 | 53653.0 |
| solar_mw | 34320 | 8071.2 | 12291.3 | 0.0 | 8.0 | 311.5 | 12883.8 | 58050.6 |
| gas_mw | 34320 | 6529.9 | 3824.9 | 1017.1 | 3531.0 | 5645.7 | 8573.6 | 20161.5 |
| load_forecast_mw | 34270 | 53598.5 | 8918.0 | 30893.2 | 46333.6 | 53416.2 | 60720.1 | 74586.0 |
| wind_forecast_mw | 34317 | 15708.2 | 11206.2 | 248.2 | 6557.2 | 13123.5 | 22655.5 | 52947.4 |
| solar_forecast_mw | 34317 | 8088.0 | 12222.1 | 0.0 | 0.0 | 343.2 | 13107.0 | 58371.4 |
| wind_solar_mw | 34320 | 23860.2 | 14209.5 | 132.0 | 11899.4 | 22171.0 | 34134.5 | 67832.9 |

## Coverage

- **Start:** 2023-01-01 00:00:00+01:00
- **End:** 2026-11-30 23:00:00+01:00
- **Expected hours:** 34320
- **Actual hours:** 34320
- **Coverage:** 100.0%

## Missingness

| Column | Missing | % |
|--------|---------|---|
| price_eur_mwh | 0 | 0.0% |
| load_mw | 0 | 0.0% |
| wind_mw | 0 | 0.0% |
| solar_mw | 0 | 0.0% |
| gas_mw | 0 | 0.0% |
| load_forecast_mw | 50 | 0.146% |
| wind_forecast_mw | 3 | 0.009% |
| solar_forecast_mw | 3 | 0.009% |
| wind_solar_mw | 0 | 0.0% |

## Duplicates

Duplicate timestamps: **0**


## Outliers (Physical Bounds)

| Column | Below Min | Above Max | Bounds |
|--------|-----------|-----------|--------|
| price_eur_mwh | 0 | 0 | [-500, 4000] |
| load_mw | 0 | 0 | [25000, 85000] |
| wind_mw | 0 | 0 | [0, 100000] |
| solar_mw | 0 | 0 | [0, 100000] |
| wind_solar_mw | 0 | 0 | [0, 100000] |

## DST Transitions (Timezone: Europe/Berlin)

| Date | Hours | Type |
|------|-------|------|
| 2023-03-26 | 23 | spring-forward (23h) |
| 2023-10-29 | 25 | fall-back (25h) |
| 2024-03-31 | 23 | spring-forward (23h) |
| 2024-10-27 | 25 | fall-back (25h) |
| 2025-03-30 | 23 | spring-forward (23h) |
| 2025-10-26 | 25 | fall-back (25h) |
| 2026-03-29 | 23 | spring-forward (23h) |
| 2026-10-25 | 25 | fall-back (25h) |

## Gaps

No gaps detected. The hourly series is continuous.


## Notable Observations

- **Negative prices:** 1793 hours (5.22%)
  - Min negative price: €-500.00/MWh
  - They occur in hours of high wind and solar output and low demand

## Cross-check against the ENTSO-E API

The same quantities were downloaded separately from the ENTSO-E Transparency Platform API for June 2024 to May 2026 (`data/reference/`). Hour by hour:

| Series | Hours compared | Correlation | Mean abs. difference (MW) | Relative to mean |
|--------|----------------|-------------|---------------------------|------------------|
| load_mw | 17520 | 0.9990 | 93.4 | 0.17% |
| wind_mw | 17520 | 1.0000 | 13.6 | 0.09% |
| solar_mw | 17520 | 0.9997 | 58.2 | 0.70% |
| gas_mw | 17520 | 1.0000 | 0.1 | 0.00% |
| load_forecast_mw | 17519 | 1.0000 | 0.1 | 0.00% |
| wind_forecast_mw | 17518 | 1.0000 | 0.1 | 0.00% |
| solar_forecast_mw | 10512 | 1.0000 | 1.1 | 0.01% |

Small differences in measured load, wind and solar are later revisions by the system operators. Prices are not compared: the ENTSO-E price download mixed hourly and quarter-hourly products and was discarded.

## Extra rule checks

Rules from: built-in rule set. 5 of 5 passed.

| Rule | Result | Description |
|------|--------|-------------|
| no_missing_prices | PASS | Prices must not be missing |
| price_within_exchange_limits | PASS | Prices within the harmonised day-ahead limits |
| load_positive | PASS | Load must be positive |
| wind_non_negative | PASS | Wind generation cannot be negative |
| solar_near_zero_at_night | PASS | Solar output between 23:00 and 04:00 stays below 250 MW (metering noise only) |
