"""
Daily live forecast.

    python3 -m src.live                 forecast tomorrow, score earlier forecasts
    python3 -m src.live --allow-late    also issue a forecast after the auction closed
    python3 -m src.live --date 2027-01-15

Each run
  1. downloads the hours published since the end of the study dataset,
  2. fits the models on everything known and forecasts the 24 hours of the
     next delivery day,
  3. appends the forecast to data/live/forecasts.csv, stamped with the time
     it was issued,
  4. scores every earlier forecast whose prices have since been published,
  5. writes docs/live.js for the dashboard.

A forecast is only counted in the track record if it was issued before the
day-ahead auction closed (12:00 Berlin time on the day before delivery). The
scheduled GitHub Actions run does this every morning, and the commit time of
each forecast is public, so the record cannot be written with hindsight.
"""
import argparse
import json
import logging
import math
from datetime import datetime, timedelta, timezone

import lightgbm as lgb
import numpy as np
import pandas as pd

from src.config import (
    CALIB_DAYS, DASHBOARD_DIR, DATA_DIR, END_DATE, INTERVAL_COVERAGE,
    LGBM_PARAMS, SMARD_SERIES, TIMEZONE,
)
from src.features import ALL_FEATURES, BASE_FEATURES, TARGET, build_features
from src.ingest import fetch_column, load_series

logger = logging.getLogger("live")

LIVE_DIR = DATA_DIR / "live"
FORECAST_FILE = LIVE_DIR / "forecasts.csv"
RECENT_FILE = LIVE_DIR / "recent_hourly.csv"
TSO_INPUTS = ["wind_forecast_mw", "solar_forecast_mw", "load_forecast_mw"]
Q_LO = (1 - INTERVAL_COVERAGE) / 2
Q_HI = 1 - Q_LO


def load_frame(delivery_day: pd.Timestamp) -> pd.DataFrame:
    """Study dataset plus everything published since, up to the end of the delivery day."""
    frozen = pd.DataFrame({c: load_series(c) for c in SMARD_SERIES})
    until = (delivery_day + pd.DateOffset(days=1)).strftime("%Y-%m-%d")
    recent = pd.DataFrame({c: fetch_column(c, END_DATE, until) for c in SMARD_SERIES})

    LIVE_DIR.mkdir(parents=True, exist_ok=True)
    recent.round(2).to_csv(RECENT_FILE)

    frame = pd.concat([frozen, recent])
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    hours = pd.date_range(frame.index.min(), delivery_day + pd.DateOffset(days=1),
                          freq="h", inclusive="left", tz=TIMEZONE)
    return frame.reindex(hours)


def make_forecast(frame: pd.DataFrame, delivery_day: pd.Timestamp) -> pd.DataFrame:
    """Forecast the hours of one delivery day from data dated before it."""
    feat = build_features(frame, drop_incomplete=False)
    day = feat.index.normalize()
    target_rows = feat[day == delivery_day]
    if target_rows["price_lag_24h"].isna().any():
        raise RuntimeError("Prices for the day before delivery are not published yet")

    # Use only inputs that are already published for the whole delivery day.
    # The public mirror posts measured wind and solar output later than the
    # system operators do, so those features can be missing on the day.
    features = [f for f in BASE_FEATURES if target_rows[f].notna().all()]
    dropped = [f for f in BASE_FEATURES if f not in features]
    if dropped:
        logger.info(f"Not published yet, left out today: {', '.join(dropped)}")
    known = feat[(day < delivery_day) & feat[TARGET].notna()].dropna(subset=features)

    out = pd.DataFrame(index=target_rows.index)
    out["forecast"] = lgb.LGBMRegressor(**LGBM_PARAMS).fit(
        known[features], known[TARGET]).predict(target_rows[features])

    # Split conformal: quantile models see nothing from the last CALIB_DAYS days,
    # which are then used to measure how far the raw band is off.
    cutoff = delivery_day - pd.DateOffset(days=CALIB_DAYS)
    train, calib = known[known.index < cutoff], known[known.index >= cutoff]
    band = {}
    for name, alpha in (("lo", Q_LO), ("hi", Q_HI)):
        model = lgb.LGBMRegressor(**{**LGBM_PARAMS, "objective": "quantile", "alpha": alpha})
        model.fit(train[features], train[TARGET])
        band[name] = (model.predict(calib[features]), model.predict(target_rows[features]))
    lo_c, hi_c = np.minimum(band["lo"][0], band["hi"][0]), np.maximum(band["lo"][0], band["hi"][0])
    score = np.maximum(lo_c - calib[TARGET].values, calib[TARGET].values - hi_c)
    n = len(score)
    q = np.quantile(score, min(1.0, math.ceil((n + 1) * INTERVAL_COVERAGE) / n), method="higher")
    out["lower"] = np.minimum(band["lo"][1], band["hi"][1]) - q
    out["upper"] = np.maximum(band["lo"][1], band["hi"][1]) + q

    # Second model only when the operators' forecasts for the day are already out.
    out["forecast_with_tso"] = np.nan
    if frame.loc[target_rows.index, TSO_INPUTS].notna().all().all():
        with_tso = features + [f for f in ALL_FEATURES if f not in BASE_FEATURES]
        known_all = known.dropna(subset=with_tso)
        out["forecast_with_tso"] = lgb.LGBMRegressor(**LGBM_PARAMS).fit(
            known_all[with_tso], known_all[TARGET]).predict(target_rows[with_tso])
    else:
        logger.info("TSO forecasts for the delivery day are not published yet: base model only")
    out = out.round(2)
    out["features_used"] = len(features)
    return out


def read_forecasts() -> pd.DataFrame:
    if not FORECAST_FILE.exists():
        return pd.DataFrame(columns=["delivery_hour", "issued_at_utc", "before_gate_closure",
                                     "forecast", "lower", "upper", "forecast_with_tso",
                                     "features_used"])
    return pd.read_csv(FORECAST_FILE)


def write_dashboard_file(frame: pd.DataFrame, forecasts: pd.DataFrame) -> dict:
    """Score published days and write docs/live.js."""
    f = forecasts.copy()
    f.index = pd.to_datetime(f["delivery_hour"], utc=True).dt.tz_convert(TIMEZONE)
    f["actual"] = frame[TARGET].reindex(f.index).values
    f["naive"] = frame[TARGET].shift(168).reindex(f.index).values
    f["prev_day"] = frame[TARGET].shift(24).reindex(f.index).values
    f["dir_ok"] = (f["forecast"] > f["prev_day"]) == (f["actual"] > f["prev_day"])
    f["inside"] = (f["actual"] >= f["lower"]) & (f["actual"] <= f["upper"])
    f["day"] = f.index.strftime("%Y-%m-%d")

    days = []
    for day, g in f.groupby("day"):
        scored = g["actual"].notna().all()
        days.append({
            "day": day,
            "issued_at_utc": g["issued_at_utc"].iloc[0],
            "before_gate_closure": bool(g["before_gate_closure"].iloc[0]),
            "features_used": int(g["features_used"].iloc[0]),
            "scored": bool(scored),
            "t": [int(ts.timestamp()) for ts in g.index],
            "forecast": g["forecast"].tolist(),
            "lower": g["lower"].tolist(),
            "upper": g["upper"].tolist(),
            "tso": [None if pd.isna(v) else v for v in g["forecast_with_tso"]],
            "actual": [None if pd.isna(v) else round(float(v), 2) for v in g["actual"]],
            "mae": round(float((g["actual"] - g["forecast"]).abs().mean()), 2) if scored else None,
            "naive_mae": round(float((g["actual"] - g["naive"]).abs().mean()), 2) if scored else None,
            "bias": round(float((g["forecast"] - g["actual"]).mean()), 2) if scored else None,
            "direction": round(float(100 * g["dir_ok"].mean()), 1) if scored else None,
            "coverage": round(float(100 * g["inside"].mean()), 1) if scored else None,
        })

    counted = f[f["before_gate_closure"].astype(bool) & f["actual"].notna()]
    record = {"days": int(counted["day"].nunique())}
    if len(counted):
        record.update({
            "mae": round(float((counted["actual"] - counted["forecast"]).abs().mean()), 2),
            "naive_mae": round(float((counted["actual"] - counted["naive"]).abs().mean()), 2),
            "coverage": round(float(100 * counted["inside"].mean()), 1),
            "direction": round(float(100 * counted["dir_ok"].mean()), 1),
            "bias": round(float((counted["forecast"] - counted["actual"]).mean()), 2),
        })
    payload = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
        "record": record,
        "days": days[-45:],
    }
    (DASHBOARD_DIR / "live.js").write_text(
        "window.LIVE_DATA = " + json.dumps(payload, separators=(",", ":")) + ";\n")
    return record


def main() -> None:
    parser = argparse.ArgumentParser(description="Issue and score the daily day-ahead forecast")
    parser.add_argument("--date", help="delivery day, YYYY-MM-DD (default: tomorrow, Berlin time)")
    parser.add_argument("--allow-late", action="store_true",
                        help="issue a forecast even though the auction for that day has closed")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    now = pd.Timestamp.now(tz=TIMEZONE)
    delivery_day = (pd.Timestamp(args.date, tz=TIMEZONE) if args.date
                    else now.normalize() + pd.DateOffset(days=1))
    gate_closure = delivery_day - pd.DateOffset(days=1) + pd.Timedelta(hours=12)
    in_time = now < gate_closure
    logger.info(f"Delivery day {delivery_day.date()}, auction closes {gate_closure:%Y-%m-%d %H:%M} Berlin, "
                f"now {now:%Y-%m-%d %H:%M} ({'in time' if in_time else 'after the close'})")

    frame = load_frame(delivery_day)
    forecasts = read_forecasts()
    day_key = delivery_day.strftime("%Y-%m-%d")
    already = forecasts["delivery_hour"].astype(str).str.startswith(day_key).any()

    if already:
        logger.info("A forecast for this day is already on file; it is never overwritten")
    elif not in_time and not args.allow_late:
        logger.info("The auction for this day has closed; no forecast issued (use --allow-late to force)")
    else:
        new = make_forecast(frame, delivery_day)
        new.insert(0, "before_gate_closure", in_time)
        new.insert(0, "issued_at_utc", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        new.insert(0, "delivery_hour", new.index.strftime("%Y-%m-%dT%H:%M:%S%z"))
        forecasts = pd.concat([forecasts, new.reset_index(drop=True)], ignore_index=True)
        forecasts.to_csv(FORECAST_FILE, index=False)
        logger.info(f"Forecast issued: mean {new['forecast'].mean():.1f} €/MWh, "
                    f"range {new['forecast'].min():.1f} to {new['forecast'].max():.1f}")

    record = write_dashboard_file(frame, forecasts)
    logger.info(f"Track record (issued before the close, prices published): {record}")


if __name__ == "__main__":
    main()
