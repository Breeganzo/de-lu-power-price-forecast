"""
Writes docs/data.js, the data file behind the dashboard in docs/index.html.

The dashboard is a static page: open docs/index.html in a browser, or serve
the docs/ folder with GitHub Pages. It reads nothing but this file.
"""
import json
import logging

import numpy as np
import pandas as pd

from src.config import (
    CALIB_DAYS, DASHBOARD_DIR, END_DATE, INTERVAL_COVERAGE, MARKET,
    SPREAD_HOURS, START_DATE, TIMEZONE,
)

logger = logging.getLogger(__name__)


def _round(values, digits=1):
    return [None if pd.isna(v) else round(float(v), digits) for v in values]


def write_dashboard_data(df: pd.DataFrame, results: dict, products: dict) -> None:
    base, tso = results["base"], results["tso"]
    test, test_tso = base["test"], tso["test"]
    mb, mt = base["metrics"], tso["metrics"]

    abs_err = pd.DataFrame({
        "naive": (test["actual"] - test["naive"]).abs(),
        "base": (test["actual"] - test["pred"]).abs(),
        "tso": (test["actual"] - test_tso["pred"]).abs(),
    })
    by_hour = abs_err.groupby(test.index.hour).mean()
    month = test.index.strftime("%Y-%m")
    by_month = abs_err.groupby(month).mean()

    daily = df.resample("D").mean(numeric_only=True)

    data = {
        "meta": {
            "market": MARKET,
            "timezone": TIMEZONE,
            "data_start": START_DATE,
            "data_end": str(df.index.max().date()),
            "hours_total": int(len(df)),
            "test_start": str(test.index[0].date()),
            "test_end": str(test.index[-1].date()),
            "test_days": mb["n_days"],
            "test_hours": mb["n_hours"],
            "coverage_target": round(100 * INTERVAL_COVERAGE),
            "calib_days": CALIB_DAYS,
            "spread_hours": SPREAD_HOURS,
            "negative_hours_total": int((df["price_eur_mwh"] < 0).sum()),
        },
        "models": [
            {"key": "naive", "name": "Seasonal naive", "mae": mb["naive_mae"], "rmse": mb["naive_rmse"]},
            {"key": "ridge", "name": "Ridge regression", "mae": mb["ridge_mae"], "rmse": mb["ridge_rmse"]},
            {"key": "base", "name": "LightGBM, base features", "mae": mb["lgbm_mae"], "rmse": mb["lgbm_rmse"]},
            {"key": "tso", "name": "LightGBM, base + TSO forecasts", "mae": mt["lgbm_mae"], "rmse": mt["lgbm_rmse"]},
        ],
        "metrics": {
            "base": {k: mb[k] for k in ("improvement_pct", "direction_accuracy", "pi_coverage",
                                        "pi_coverage_raw", "pi_avg_width", "peak_mae", "offpeak_mae",
                                        "negative_mae", "negative_hours", "bias", "dm_stat")},
            "tso": {k: mt[k] for k in ("improvement_pct", "direction_accuracy", "pi_coverage",
                                       "pi_avg_width", "peak_mae", "offpeak_mae", "negative_mae", "bias")},
        },
        "hourly": {
            "t": [int(ts.timestamp()) for ts in test.index],
            "actual": _round(test["actual"]),
            "base": _round(test["pred"]),
            "lo": _round(test["lo"]),
            "hi": _round(test["hi"]),
            "tso": _round(test_tso["pred"]),
            "naive": _round(test["naive"]),
        },
        "by_hour": {k: _round(by_hour[k], 2) for k in by_hour},
        "by_month": {"months": list(by_month.index), **{k: _round(by_month[k], 2) for k in by_month}},
        "importance": [{"feature": f, "share": round(float(s), 2)}
                       for f, s in base["importance"].head(10).items()],
        "importance_tso": [{"feature": f, "share": round(float(s), 2)}
                           for f, s in tso["importance"].head(10).items()],
        "products": products["errors"],
        "capture": products["capture"],
        "history": {
            "t": [int(ts.timestamp()) for ts in daily.index],
            "price": _round(daily["price_eur_mwh"]),
            "wind_gw": _round(daily["wind_mw"] / 1000, 2),
            "solar_gw": _round(daily["solar_mw"] / 1000, 2),
            "load_gw": _round(daily["load_mw"] / 1000, 2),
        },
    }

    def clean(obj):
        if isinstance(obj, dict):
            return {k: clean(v) for k, v in obj.items()}
        if isinstance(obj, list):
            return [clean(v) for v in obj]
        if isinstance(obj, (np.floating, float)):
            return None if np.isnan(obj) else round(float(obj), 3)
        if isinstance(obj, np.integer):
            return int(obj)
        return obj

    path = DASHBOARD_DIR / "data.js"
    path.write_text("window.DASHBOARD_DATA = " + json.dumps(clean(data), separators=(",", ":")) + ";\n")
    logger.info(f"Dashboard data written to docs/{path.name} ({path.stat().st_size // 1024} kB)")
