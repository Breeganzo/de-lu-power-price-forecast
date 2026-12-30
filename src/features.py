"""
Phase 2 (part 1): feature engineering.

Every feature for delivery day D is built only from information that exists
when the day-ahead auction closes at 12:00 on D-1:

  * Day-ahead prices for D-1 were published on D-2, so price lags start at 24h.
  * Measured load, wind, solar and gas output for the afternoon of D-1 do not
    exist yet at 12:00 on D-1, so measured fundamentals are lagged by 48h (the
    same hour on D-2) or more.
  * The TSO day-ahead forecasts for D are kept in a separate feature group,
    because their publication deadline is not strictly before the auction
    (see FORECAST_FEATURES below).

tests/test_no_lookahead.py checks these rules mechanically.
"""
import logging

import pandas as pd

logger = logging.getLogger(__name__)

TARGET = "price_eur_mwh"

PRICE_LAG = 24          # hours; D-1 prices are known before the auction for D
FUNDAMENTAL_LAG = 48    # hours; measured data for D-2 is complete by 12:00 D-1
WEEK = 168

CALENDAR_FEATURES = ["hour", "dow", "month", "is_weekend", "is_peak"]

PRICE_FEATURES = [
    "price_lag_24h", "price_lag_48h", "price_lag_168h",
    "price_7d_mean", "price_7d_std", "price_spread_24_168",
]

FUNDAMENTAL_FEATURES = [
    "load_lag_48h", "load_lag_168h",
    "wind_lag_48h", "wind_lag_168h",
    "solar_lag_48h", "solar_lag_168h",
    "gas_lag_48h", "gas_lag_168h",
    "wind_7d_mean", "load_24h_mean",
    "wind_penetration_lag48", "renewable_share_lag48",
    "wind_forecast_error_lag48", "solar_forecast_error_lag48",
    "load_forecast_error_lag48",
]

# TSO day-ahead forecasts for the delivery day itself. Regulation (EU) 543/2013
# requires the load forecast before the auction, but allows the wind and solar
# forecast to be published as late as 18:00 on D-1. They are used here as a
# stand-in for the weather-based forecasts market participants hold at 12:00.
FORECAST_FEATURES = [
    "wind_forecast_da", "solar_forecast_da", "load_forecast_da",
    "residual_load_forecast",
]

BASE_FEATURES = CALENDAR_FEATURES + PRICE_FEATURES + FUNDAMENTAL_FEATURES
ALL_FEATURES = BASE_FEATURES + FORECAST_FEATURES


def peak_mask(index: pd.DatetimeIndex) -> pd.Series:
    """Peak-load product hours: Monday to Friday, 08:00-20:00 local time."""
    return pd.Series(
        (index.hour >= 8) & (index.hour < 20) & (index.dayofweek < 5),
        index=index,
    )


def build_features(df: pd.DataFrame, drop_incomplete: bool = True) -> pd.DataFrame:
    """Return the hourly frame with all model features added.

    Rows without a full feature history (the first nine days) are dropped,
    unless drop_incomplete is False (used by the live forecast, where the
    delivery day has no price yet and some inputs may still be unpublished).
    """
    logger.info("=" * 60)
    logger.info("PHASE 2a: FEATURE ENGINEERING")
    logger.info("=" * 60)

    feat = df.copy()
    price = feat[TARGET]

    # Calendar: known for any future hour.
    feat["hour"] = feat.index.hour
    feat["dow"] = feat.index.dayofweek
    feat["month"] = feat.index.month
    feat["is_weekend"] = (feat["dow"] >= 5).astype(int)
    feat["is_peak"] = peak_mask(feat.index).astype(int)

    # Prices.
    feat["price_lag_24h"] = price.shift(PRICE_LAG)
    feat["price_lag_48h"] = price.shift(48)
    feat["price_lag_168h"] = price.shift(WEEK)
    feat["price_7d_mean"] = price.shift(PRICE_LAG).rolling(WEEK).mean()
    feat["price_7d_std"] = price.shift(PRICE_LAG).rolling(WEEK).std()
    feat["price_spread_24_168"] = feat["price_lag_24h"] - feat["price_lag_168h"]

    # Measured fundamentals.
    for name in ("load", "wind", "solar", "gas"):
        col = feat[f"{name}_mw"]
        feat[f"{name}_lag_48h"] = col.shift(FUNDAMENTAL_LAG)
        feat[f"{name}_lag_168h"] = col.shift(WEEK)
    feat["wind_7d_mean"] = feat["wind_mw"].shift(FUNDAMENTAL_LAG).rolling(WEEK).mean()
    feat["load_24h_mean"] = feat["load_mw"].shift(FUNDAMENTAL_LAG).rolling(24).mean()
    feat["wind_penetration_lag48"] = feat["wind_lag_48h"] / feat["load_lag_48h"]
    feat["renewable_share_lag48"] = (
        (feat["wind_lag_48h"] + feat["solar_lag_48h"]) / feat["load_lag_48h"]
    )

    # TSO forecasts. The solar forecast is empty at night, which means zero
    # output, not a missing value. A few forecast hours are missing and carried forward.
    solar_fc = feat["solar_forecast_mw"].fillna(0.0)
    load_fc = feat["load_forecast_mw"].ffill()
    wind_fc = feat["wind_forecast_mw"].ffill()

    feat["wind_forecast_da"] = wind_fc
    feat["solar_forecast_da"] = solar_fc
    feat["load_forecast_da"] = load_fc
    feat["residual_load_forecast"] = load_fc - wind_fc - solar_fc

    # How wrong the TSO forecast was two days ago (the latest day fully known).
    feat["wind_forecast_error_lag48"] = (feat["wind_mw"] - wind_fc).shift(FUNDAMENTAL_LAG)
    feat["solar_forecast_error_lag48"] = (feat["solar_mw"] - solar_fc).shift(FUNDAMENTAL_LAG)
    feat["load_forecast_error_lag48"] = (feat["load_mw"] - load_fc).shift(FUNDAMENTAL_LAG)

    if not drop_incomplete:
        return feat

    n_before = len(feat)
    feat = feat.dropna(subset=ALL_FEATURES)
    logger.info(f"Features: {len(BASE_FEATURES)} base + {len(FORECAST_FEATURES)} TSO forecast")
    logger.info(f"Dropped {n_before - len(feat)} warm-up rows without full history")
    logger.info(f"Feature matrix: {feat.shape[0]} rows x {feat.shape[1]} columns")
    return feat
