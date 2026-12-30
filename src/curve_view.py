"""
Phase 3: from hourly forecasts to delivery products and decisions.

Power is traded in products, not single hours. This module rolls the hourly
day-ahead forecasts up into the standard ones (base, peak, off-peak) and asks
two questions:

  1. How accurate is the forecast at product level, per day and per week?
  2. Is the forecast good enough to choose hours? A flexible asset (a battery,
     a shiftable load) must pick its cheap and expensive hours before the
     auction. The share of the perfect-foresight spread that a forecast
     captures is a direct measure of its economic value.

There is deliberately no profit-and-loss backtest against forward prices: the
dataset contains no forward or futures quotes, and inventing a proxy for them
would produce numbers that mean nothing.
"""
import logging

import numpy as np
import pandas as pd

from src.config import OUTPUT_DIR, SPREAD_HOURS
from src.features import peak_mask

logger = logging.getLogger(__name__)


def daily_products(hourly: pd.Series) -> pd.DataFrame:
    """Daily base, peak and off-peak averages of an hourly price series.

    Peak is defined on weekdays only; on weekends the column is empty.
    """
    peak = peak_mask(hourly.index)
    day = hourly.index.date
    return pd.DataFrame({
        "base": hourly.groupby(day).mean(),
        "peak": hourly[peak.values].groupby(day[peak.values]).mean(),
        "offpeak": hourly[~peak.values].groupby(day[~peak.values]).mean(),
    })


def product_errors(actual: pd.Series, forecast: pd.Series) -> dict:
    """MAE and bias of daily and weekly product prices."""
    a, f = daily_products(actual), daily_products(forecast)
    out = {}
    for product in ("base", "peak", "offpeak"):
        diff = (f[product] - a[product]).dropna()
        out[f"{product}_mae"] = float(diff.abs().mean())
        out[f"{product}_bias"] = float(diff.mean())

    # Weekly baseload over complete Monday-to-Sunday weeks.
    week = pd.Index(actual.index.tz_localize(None).to_period("W"))
    hours = actual.groupby(week).size()
    full = hours[hours >= 167].index
    wa = actual.groupby(week).mean().loc[full]
    wf = forecast.groupby(week).mean().loc[full]
    out["week_base_mae"] = float((wf - wa).abs().mean())
    out["n_weeks"] = len(full)
    return out


def spread_capture(actual: pd.Series, forecast: pd.Series, k: int = SPREAD_HOURS) -> dict:
    """Buy the k cheapest forecast hours of each day, sell the k dearest.

    Returns the average realised spread, the perfect-foresight spread and
    their ratio. One MWh per hour, no efficiency losses, price taker.
    """
    realised, perfect = [], []
    for _, idx in actual.groupby(actual.index.date).groups.items():
        a, f = actual.loc[idx], forecast.loc[idx]
        if len(a) < 2 * k or f.isna().any():
            continue
        order = np.argsort(f.values, kind="stable")
        realised.append(a.values[order[-k:]].mean() - a.values[order[:k]].mean())
        best = np.sort(a.values)
        perfect.append(best[-k:].mean() - best[:k].mean())
    realised, perfect = np.array(realised), np.array(perfect)
    return {
        "realised": float(realised.mean()),
        "perfect": float(perfect.mean()),
        "capture_pct": float(100 * realised.sum() / perfect.sum()),
        "n_days": len(realised),
    }


def run_curve_translation(results: dict) -> dict:
    """Evaluate the forecasts at product level and append the section to the report."""
    logger.info("=" * 60)
    logger.info("PHASE 3: PRODUCTS AND HOUR SELECTION")
    logger.info("=" * 60)

    base, tso = results["base"]["test"], results["tso"]["test"]
    actual = base["actual"]
    series = {
        "Seasonal naive": base["naive"],
        "LightGBM, base features": base["pred"],
        "LightGBM, base + TSO forecasts": tso["pred"],
    }

    errors = {name: product_errors(actual, s) for name, s in series.items()}
    capture = {name: spread_capture(actual, s) for name, s in series.items()}
    n_weeks = errors["Seasonal naive"]["n_weeks"]
    perfect = capture["Seasonal naive"]["perfect"]

    lines = [
        "",
        "# Products and hour selection",
        "",
        "## Accuracy at product level",
        "",
        "Hourly forecasts averaged into the daily base (all hours), peak (Monday to Friday, 08:00-20:00) "
        f"and off-peak products, and into weekly baseload over the {n_weeks} complete weeks of the test period. "
        "The weekly figure averages seven successive day-ahead forecasts; it is not a week-ahead forecast.",
        "",
        "| Model | Day base MAE | Day peak MAE | Day off-peak MAE | Day base bias | Week base MAE |",
        "|-------|--------------|--------------|------------------|---------------|---------------|",
    ]
    for name, e in errors.items():
        lines.append(
            f"| {name} | {e['base_mae']:.2f} | {e['peak_mae']:.2f} | {e['offpeak_mae']:.2f} "
            f"| {e['base_bias']:+.2f} | {e['week_base_mae']:.2f} |"
        )
        logger.info(f"  {name}: day base MAE {e['base_mae']:.2f}, peak {e['peak_mae']:.2f}, "
                    f"week base {e['week_base_mae']:.2f}")

    lines += [
        "",
        "All values in €/MWh. Bias is forecast minus actual.",
        "",
        "## Choosing hours with the forecast",
        "",
        f"Each day, buy the {SPREAD_HOURS} hours the forecast ranks cheapest and sell the {SPREAD_HOURS} it ranks dearest, "
        "one MWh per hour, at the realised day-ahead prices. "
        f"With perfect foresight this spread averages {perfect:.2f} €/MWh over the test period.",
        "",
        "| Hours chosen with | Realised spread (€/MWh) | Share of perfect foresight |",
        "|-------------------|-------------------------|----------------------------|",
    ]
    for name, c in capture.items():
        lines.append(f"| {name} | {c['realised']:.2f} | {c['capture_pct']:.1f}% |")
        logger.info(f"  {name}: spread capture {c['capture_pct']:.1f}%")

    lines += [
        "",
        "This ignores storage losses, power and energy limits beyond the hour count, and any effect of the "
        "asset's own bids on the price. It measures how well the forecast orders the hours of a day, "
        "which is what scheduling a flexible asset in the day-ahead auction depends on.",
        "",
        "## What is not claimed",
        "",
        "- No trading profit. The data has no forward or futures prices, so there is nothing to mark a position against.",
        "- No intraday or balancing view. The target is the day-ahead auction price only.",
        "- Since 1 October 2025 the auction clears in 15-minute steps. The target here is the hourly average of those prices.",
        "",
    ]

    with open(OUTPUT_DIR / "model_results.md", "a") as f:
        f.write("\n".join(lines))
    logger.info("Product section appended to outputs/model_results.md")
    return {"errors": errors, "capture": capture}
