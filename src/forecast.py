"""
Phase 2 (part 2): walk-forward forecasting and validation.

Models
  1. Seasonal naive: the price of the same hour one week earlier.
  2. Ridge regression on the base features (linear reference).
  3. LightGBM on the base features (point forecast + quantile models).
  4. LightGBM on the base features plus the TSO day-ahead forecasts.

Validation
  Expanding-window walk-forward. For every delivery day the models are
  refitted on all earlier days and predict the 24 hours of that day.

Prediction intervals
  Quantile regression gives a raw band. It is then adjusted with conformalized
  quantile regression: for each day the adjustment is taken from the forecast
  errors of the previous CALIB_DAYS days, all of which are known by then. No
  part of the test period is used to tune its own intervals.
"""
import logging
import math
import warnings
from datetime import timedelta

import lightgbm as lgb
from joblib import Parallel, delayed
import numpy as np
import pandas as pd
from scipy import stats
from sklearn.linear_model import Ridge
from sklearn.preprocessing import StandardScaler

from src.config import (
    CALIB_DAYS, INTERVAL_COVERAGE, LGBM_PARAMS, OUTPUT_DIR, TEST_DAYS,
    TRAIN_MIN_DAYS, WALK_FORWARD_WORKERS,
)
from src.features import ALL_FEATURES, BASE_FEATURES, TARGET, peak_mask

logger = logging.getLogger(__name__)

Q_LO = (1 - INTERVAL_COVERAGE) / 2
Q_HI = 1 - Q_LO


# --------------------------------------------------------------------------
# Walk-forward
# --------------------------------------------------------------------------

def walk_forward(df: pd.DataFrame, features: list[str], label: str,
                 with_ridge: bool = False) -> tuple[pd.DataFrame, lgb.LGBMRegressor]:
    """Out-of-sample forecasts for the calibration block plus the test period.

    Returns the hourly forecasts and the model fitted for the last day.
    """
    logger.info("")
    logger.info(f"WALK-FORWARD: {label} ({len(features)} features)")

    day = np.array(df.index.date)
    days = sorted(set(day))
    last_day = days[-1]
    test_start = last_day - timedelta(days=TEST_DAYS - 1)
    oos_start = test_start - timedelta(days=CALIB_DAYS)
    oos_days = [d for d in days if d >= oos_start]

    train_days = (oos_start - days[0]).days
    if train_days < TRAIN_MIN_DAYS:
        raise ValueError(f"Only {train_days} training days, need {TRAIN_MIN_DAYS}")
    logger.info(f"  First training window: {train_days} days")
    logger.info(f"  Interval calibration block: {oos_start} to {test_start - timedelta(days=1)}")
    logger.info(f"  Test period: {test_start} to {last_day} ({TEST_DAYS} days)")

    # Rows are in time order, so "all earlier days" is a prefix of the arrays.
    X = df[features].to_numpy(dtype=float)
    y = df[TARGET].to_numpy(dtype=float)
    bounds = [(np.searchsorted(day, d, side="left"), np.searchsorted(day, d, side="right"))
              for d in oos_days]

    # Delivery days are independent of each other, so they are fitted in parallel.
    fitted = Parallel(n_jobs=WALK_FORWARD_WORKERS)(
        delayed(_fit_day)(X, y, start, stop, with_ridge) for start, stop in bounds
    )

    first = bounds[0][0]
    oos = pd.DataFrame({
        "actual": y[first:],
        "pred": np.concatenate([f["pred"] for f in fitted]),
        "naive": df[TARGET].shift(168).to_numpy()[first:],
        "prev_day": df["price_lag_24h"].to_numpy()[first:],
        "lo_raw": np.concatenate([f["lo"] for f in fitted]),
        "hi_raw": np.concatenate([f["hi"] for f in fitted]),
    }, index=df.index[first:])
    if with_ridge:
        oos["ridge"] = np.concatenate([f["ridge"] for f in fitted])

    # Separate quantile models can cross; keep the band ordered.
    lo = oos[["lo_raw", "hi_raw"]].min(axis=1)
    hi = oos[["lo_raw", "hi_raw"]].max(axis=1)
    oos["lo_raw"], oos["hi_raw"] = lo, hi

    # The model for the last delivery day, refitted with feature names, is the
    # one inspected for feature importance and SHAP values.
    last_start = bounds[-1][0]
    model = lgb.LGBMRegressor(**LGBM_PARAMS).fit(
        df[features].iloc[:last_start], df[TARGET].iloc[:last_start])
    return oos, model


def _fit_day(X: np.ndarray, y: np.ndarray, start: int, stop: int, with_ridge: bool) -> dict:
    """Fit on every row before `start` and predict rows start..stop (one delivery day)."""
    warnings.filterwarnings("ignore", message="X does not have valid feature names")
    X_train, y_train, X_test = X[:start], y[:start], X[start:stop]
    out = {"pred": lgb.LGBMRegressor(**LGBM_PARAMS).fit(X_train, y_train).predict(X_test)}
    for name, alpha in (("lo", Q_LO), ("hi", Q_HI)):
        params = {**LGBM_PARAMS, "objective": "quantile", "alpha": alpha}
        out[name] = lgb.LGBMRegressor(**params).fit(X_train, y_train).predict(X_test)
    if with_ridge:
        scaler = StandardScaler().fit(X_train)
        ridge = Ridge(alpha=100).fit(scaler.transform(X_train), y_train)
        out["ridge"] = ridge.predict(scaler.transform(X_test))
    return out


def conformalize(oos: pd.DataFrame, calib_days: int = CALIB_DAYS,
                 coverage: float = INTERVAL_COVERAGE) -> pd.DataFrame:
    """Rolling conformalized quantile regression (Romano et al., 2019).

    For each day, widen (or narrow) the raw band by the empirical quantile of
    the conformity scores of the previous `calib_days` days. Days without a
    full calibration history are dropped, which leaves the test period.
    """
    oos = oos.copy()
    score = np.maximum(oos["lo_raw"] - oos["actual"], oos["actual"] - oos["hi_raw"])
    day = pd.Series(oos.index.date, index=oos.index)
    days = sorted(day.unique())

    oos["lo"] = np.nan
    oos["hi"] = np.nan
    for k in range(calib_days, len(days)):
        calib = score[day.isin(days[k - calib_days:k]).values].values
        n = len(calib)
        level = min(1.0, math.ceil((n + 1) * coverage) / n)
        q = np.quantile(calib, level, method="higher")
        today = (day == days[k]).values
        oos.loc[today, "lo"] = oos.loc[today, "lo_raw"] - q
        oos.loc[today, "hi"] = oos.loc[today, "hi_raw"] + q
    return oos.dropna(subset=["lo", "hi"])


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

def _error_stats(actual: pd.Series, pred: pd.Series) -> dict:
    err = (actual - pred).abs()
    return {
        "mae": float(err.mean()),
        "rmse": float(np.sqrt(((actual - pred) ** 2).mean())),
        "p95": float(err.quantile(0.95)),
    }


def diebold_mariano(loss_benchmark: pd.Series, loss_model: pd.Series,
                    lags: int = 7) -> tuple[float, float]:
    """One-sided Diebold-Mariano test that the model beats the benchmark.

    Hourly day-ahead errors are strongly autocorrelated, so the loss
    differential is averaged per delivery day and its variance is estimated
    with a Newey-West (Bartlett) correction over `lags` days.
    """
    d = (loss_benchmark - loss_model)
    d = d.groupby(d.index.date).mean().values
    n = len(d)
    centred = d - d.mean()
    var = centred @ centred / n
    for k in range(1, lags + 1):
        var += 2 * (1 - k / (lags + 1)) * (centred[k:] @ centred[:-k]) / n
    if var <= 0:
        return float("nan"), float("nan")
    stat = d.mean() / math.sqrt(var / n)
    return float(stat), float(1 - stats.norm.cdf(stat))


def evaluate(test: pd.DataFrame) -> dict:
    """All metrics for one model on the test period."""
    a, p = test["actual"], test["pred"]
    m = {f"lgbm_{k}": v for k, v in _error_stats(a, p).items()}
    m.update({f"naive_{k}": v for k, v in _error_stats(a, test["naive"]).items()})
    m["improvement_pct"] = 100 * (1 - m["lgbm_mae"] / m["naive_mae"])
    m["rmae"] = m["lgbm_mae"] / m["naive_mae"]
    m["bias"] = float((p - a).mean())
    m["n_hours"] = len(test)
    m["n_days"] = len(set(test.index.date))

    if "ridge" in test:
        m.update({f"ridge_{k}": v for k, v in _error_stats(a, test["ridge"]).items()})
        m["ridge_improvement_pct"] = 100 * (1 - m["ridge_mae"] / m["naive_mae"])

    # Direction: will the price be above or below the same hour yesterday?
    # Yesterday's price is known at forecast time.
    m["direction_accuracy"] = float(
        100 * (np.sign(p - test["prev_day"]) == np.sign(a - test["prev_day"])).mean()
    )

    # Intervals
    m["pi_coverage_raw"] = float(100 * ((a >= test["lo_raw"]) & (a <= test["hi_raw"])).mean())
    m["pi_coverage"] = float(100 * ((a >= test["lo"]) & (a <= test["hi"])).mean())
    m["pi_avg_width"] = float((test["hi"] - test["lo"]).mean())

    # Where the errors are
    err = (a - p).abs()
    peak = peak_mask(test.index).values
    m["peak_mae"] = float(err[peak].mean())
    m["offpeak_mae"] = float(err[~peak].mean())
    negative = (a < 0).values
    m["negative_hours"] = int(negative.sum())
    m["negative_mae"] = float(err[negative].mean()) if negative.any() else float("nan")
    m["nonnegative_mae"] = float(err[~negative].mean())

    daily_std = a.groupby(a.index.date).std()
    daily_mae = err.groupby(err.index.date).mean()
    calm = daily_std <= daily_std.median()
    m["calm_day_mae"] = float(daily_mae[calm].mean())
    m["volatile_day_mae"] = float(daily_mae[~calm].mean())

    m["dm_stat"], m["dm_pvalue"] = diebold_mariano((a - test["naive"]).abs(), err)
    return m


def _gain_importance(model: lgb.LGBMRegressor, features: list[str]) -> pd.Series:
    """Share of total loss reduction attributed to each feature, in percent."""
    gain = model.booster_.feature_importance(importance_type="gain")
    return (pd.Series(100 * gain / gain.sum(), index=features)
            .sort_values(ascending=False))


def _shap_values(model, df: pd.DataFrame, features: list[str]):
    """SHAP values of the final model on the last seven days of data."""
    try:
        import shap
        X = df[features].tail(168)
        return shap.TreeExplainer(model).shap_values(X), X
    except Exception as exc:  # SHAP is optional
        logger.warning(f"  SHAP skipped: {exc}")
        return None, None


# --------------------------------------------------------------------------
# Reports
# --------------------------------------------------------------------------

FEATURE_NOTES = {
    "hour": "Daily shape: morning and evening ramps, midday solar dip",
    "dow": "Weekday pattern of industrial and commercial demand",
    "month": "Season: heating demand in winter, solar output in summer",
    "is_weekend": "Lower demand on Saturdays and Sundays",
    "is_peak": "Peak-load hours, when thermal plants more often set the price",
    "price_lag_24h": "Price of the same hour yesterday",
    "price_lag_48h": "Price of the same hour two days ago",
    "price_lag_168h": "Price of the same hour last week",
    "price_7d_mean": "Price level of the past week",
    "price_7d_std": "Price volatility of the past week",
    "price_spread_24_168": "Yesterday against last week: is the price level moving?",
    "load_lag_48h": "Measured demand two days ago",
    "load_lag_168h": "Measured demand last week",
    "wind_lag_48h": "Measured wind output two days ago",
    "wind_lag_168h": "Measured wind output last week",
    "solar_lag_48h": "Measured solar output two days ago",
    "solar_lag_168h": "Measured solar output last week",
    "gas_lag_48h": "Gas-fired output two days ago: how deep into the merit order the system was",
    "gas_lag_168h": "Gas-fired output last week",
    "wind_7d_mean": "Wind regime of the past week",
    "load_24h_mean": "Average demand over the latest fully measured day",
    "wind_penetration_lag48": "Wind as a share of demand two days ago",
    "renewable_share_lag48": "Wind plus solar as a share of demand two days ago",
    "wind_forecast_error_lag48": "How far the TSO wind forecast was off two days ago",
    "solar_forecast_error_lag48": "How far the TSO solar forecast was off two days ago",
    "load_forecast_error_lag48": "How far the TSO load forecast was off two days ago",
    "wind_forecast_da": "TSO wind forecast for the delivery hour",
    "solar_forecast_da": "TSO solar forecast for the delivery hour",
    "load_forecast_da": "TSO load forecast for the delivery hour",
    "residual_load_forecast": "Forecast demand left for dispatchable plants after wind and solar",
}


def _p_text(p: float) -> str:
    return "< 0.001" if p < 0.001 else f"{p:.3f}"


def write_model_results(base: dict, tso: dict) -> None:
    mb, mt = base["metrics"], tso["metrics"]
    tb = base["test"]
    first, last = tb.index[0].date(), tb.index[-1].date()
    dm_tso = diebold_mariano((tb["actual"] - tb["pred"]).abs(),
                             (tso["test"]["actual"] - tso["test"]["pred"]).abs())
    cov = round(100 * INTERVAL_COVERAGE)

    lines = [
        "# Model Results",
        "",
        f"Test period: {first} to {last} ({mb['n_days']} delivery days, {mb['n_hours']} hours). "
        "Every forecast is out of sample: the models are refitted for each delivery day on all earlier days.",
        "",
        "## Model comparison",
        "",
        "| Model | Features | MAE (€/MWh) | RMSE | 95th pct. abs. error | MAE vs naive |",
        "|-------|----------|-------------|------|----------------------|--------------|",
        f"| Seasonal naive (same hour last week) | - | {mb['naive_mae']:.2f} | {mb['naive_rmse']:.2f} | {mb['naive_p95']:.2f} | baseline |",
        f"| Ridge regression | {base['n_features']} base | {mb['ridge_mae']:.2f} | {mb['ridge_rmse']:.2f} | {mb['ridge_p95']:.2f} | {-mb['ridge_improvement_pct']:+.1f}% |",
        f"| LightGBM, base features | {base['n_features']} base | {mb['lgbm_mae']:.2f} | {mb['lgbm_rmse']:.2f} | {mb['lgbm_p95']:.2f} | {-mb['improvement_pct']:+.1f}% |",
        f"| LightGBM, base + TSO forecasts | {tso['n_features']} | {mt['lgbm_mae']:.2f} | {mt['lgbm_rmse']:.2f} | {mt['lgbm_p95']:.2f} | {-mt['improvement_pct']:+.1f}% |",
        "",
        "Base features use only prices up to D-1 and measured fundamentals up to D-2, "
        "so they are available before the 12:00 auction on D-1. "
        "The TSO forecast model adds the system operators' day-ahead wind, solar and load forecasts for the delivery day. "
        "Their official publication deadline for wind and solar is 18:00 on D-1, after the auction, "
        "so that row shows what forecast information of this quality is worth, not a strictly pre-auction result.",
        "",
        "## Validation of the base model",
        "",
        "| Metric | Value | Meaning |",
        "|--------|-------|---------|",
        f"| Relative MAE | {mb['rmae']:.2f} | MAE divided by the naive MAE; below 1 beats the baseline |",
        f"| Mean bias | {mb['bias']:+.2f} €/MWh | Forecast minus actual, averaged |",
        f"| Direction accuracy | {mb['direction_accuracy']:.1f}% | Price above or below the same hour yesterday, called correctly |",
        f"| Interval coverage | {mb['pi_coverage']:.1f}% | Actual price inside the {cov}% band (raw quantile band: {mb['pi_coverage_raw']:.1f}%) |",
        f"| Average interval width | {mb['pi_avg_width']:.1f} €/MWh | |",
        f"| MAE, peak hours | {mb['peak_mae']:.2f} €/MWh | Monday to Friday, 08:00-20:00 |",
        f"| MAE, off-peak hours | {mb['offpeak_mae']:.2f} €/MWh | |",
        f"| MAE, calm days | {mb['calm_day_mae']:.2f} €/MWh | Days with below-median price spread |",
        f"| MAE, volatile days | {mb['volatile_day_mae']:.2f} €/MWh | Days with above-median price spread |",
        f"| MAE, negative-price hours | {mb['negative_mae']:.2f} €/MWh | {mb['negative_hours']} hours with a price below zero |",
        f"| MAE, other hours | {mb['nonnegative_mae']:.2f} €/MWh | |",
        f"| Diebold-Mariano vs naive | {mb['dm_stat']:.2f} (p {_p_text(mb['dm_pvalue'])}) | Daily absolute-error differential, Newey-West variance, one-sided |",
        f"| Diebold-Mariano, TSO model vs base | {dm_tso[0]:.2f} (p {_p_text(dm_tso[1])}) | Same test, TSO forecast model against the base model |",
        "",
        "The same metrics for the TSO forecast model: "
        f"direction accuracy {mt['direction_accuracy']:.1f}%, "
        f"interval coverage {mt['pi_coverage']:.1f}% at an average width of {mt['pi_avg_width']:.1f} €/MWh, "
        f"peak MAE {mt['peak_mae']:.2f}, off-peak MAE {mt['offpeak_mae']:.2f}, "
        f"negative-price hours MAE {mt['negative_mae']:.2f} €/MWh.",
        "",
        "## Prediction intervals",
        "",
        f"The {cov}% band comes from two LightGBM quantile models ({Q_LO:.2f} and {Q_HI:.2f}), "
        f"adjusted each day by conformalized quantile regression on the previous {CALIB_DAYS} days of "
        "out-of-sample errors. Those days lie before the delivery day, so the test period never tunes its own intervals.",
        "",
        "## Feature importance, base model",
        "",
        "Share of the total loss reduction (gain) in the model fitted for the last test day.",
        "",
        "| Rank | Feature | Gain share | What it carries |",
        "|------|---------|-----------|-----------------|",
    ]
    for rank, (name, share) in enumerate(base["importance"].head(10).items(), 1):
        lines.append(f"| {rank} | {name} | {share:.1f}% | {FEATURE_NOTES.get(name, '')} |")

    lines += [
        "",
        "## Feature importance, TSO forecast model",
        "",
        "| Rank | Feature | Gain share | What it carries |",
        "|------|---------|-----------|-----------------|",
    ]
    for rank, (name, share) in enumerate(tso["importance"].head(5).items(), 1):
        lines.append(f"| {rank} | {name} | {share:.1f}% | {FEATURE_NOTES.get(name, '')} |")

    path = OUTPUT_DIR / "model_results.md"
    path.write_text("\n".join(lines) + "\n")
    logger.info(f"Model results written to outputs/{path.name}")


def write_forecasts_csv(base: dict, tso: dict) -> None:
    tb = base["test"]
    out = pd.DataFrame({
        "delivery_hour": tb.index.strftime("%Y-%m-%d %H:%M%z"),
        "actual_eur_mwh": tb["actual"].round(2).values,
        "forecast_eur_mwh": tb["pred"].round(2).values,
        "lower_eur_mwh": tb["lo"].round(2).values,
        "upper_eur_mwh": tb["hi"].round(2).values,
        "forecast_with_tso_eur_mwh": tso["test"]["pred"].round(2).values,
        "naive_eur_mwh": tb["naive"].round(2).values,
    })
    path = OUTPUT_DIR / "forecasts.csv"
    out.to_csv(path, index=False)
    logger.info(f"{len(out)} hourly forecasts written to outputs/{path.name}")


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------

def _run_one(df: pd.DataFrame, features: list[str], label: str, with_ridge: bool) -> dict:
    oos, model = walk_forward(df, features, label, with_ridge)
    test = conformalize(oos)
    metrics = evaluate(test)
    shap_values, shap_X = _shap_values(model, df, features)

    logger.info(f"  {label}: MAE {metrics['lgbm_mae']:.2f} €/MWh "
                f"(naive {metrics['naive_mae']:.2f}, {-metrics['improvement_pct']:+.1f}%)")
    if with_ridge:
        logger.info(f"  Ridge: MAE {metrics['ridge_mae']:.2f} €/MWh")
    logger.info(f"  Direction {metrics['direction_accuracy']:.1f}%, "
                f"interval coverage {metrics['pi_coverage']:.1f}% "
                f"(raw {metrics['pi_coverage_raw']:.1f}%), width {metrics['pi_avg_width']:.1f}")
    logger.info(f"  Peak MAE {metrics['peak_mae']:.2f}, off-peak {metrics['offpeak_mae']:.2f}, "
                f"DM {metrics['dm_stat']:.2f} (p {_p_text(metrics['dm_pvalue'])})")

    return {
        "label": label,
        "features": features,
        "n_features": len(features),
        "test": test,
        "metrics": metrics,
        "importance": _gain_importance(model, features),
        "shap_values": shap_values,
        "shap_X": shap_X,
    }


def run_forecast(df: pd.DataFrame) -> dict:
    """Run both walk-forward configurations and write the reports."""
    logger.info("=" * 60)
    logger.info("PHASE 2b: WALK-FORWARD FORECASTING")
    logger.info("=" * 60)

    base = _run_one(df, BASE_FEATURES, "LightGBM, base features", with_ridge=True)
    tso = _run_one(df, ALL_FEATURES, "LightGBM, base + TSO forecasts", with_ridge=False)

    write_model_results(base, tso)
    write_forecasts_csv(base, tso)
    return {"base": base, "tso": tso}
