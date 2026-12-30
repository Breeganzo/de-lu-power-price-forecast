"""
Optional language-model step.

When GROQ_API_KEY is set, a hosted LLM (Llama 3.3 70B through the Groq API) is
asked to do four small jobs, and every prompt and answer is logged to
logs/ai_run.jsonl:

  1. Propose extra data validation rules from the schema. The pipeline then
     runs those rules itself, in a restricted namespace.
  2. Write a short commentary on the last day of data, from computed numbers.
  3. Explain the most important features in one sentence each.
  4. Comment on the model metrics.

Without a key the pipeline runs five built-in validation rules and skips the
written notes. No number in the reports ever comes from the LLM.
"""
import json
import logging
import time
from datetime import datetime

import numpy as np
import pandas as pd

from src.config import (
    GROQ_API_KEY, GROQ_MODEL, GROQ_TEMPERATURE, LOGS_DIR, OUTPUT_DIR, TEST_DAYS,
)

logger = logging.getLogger(__name__)

LOG_FILE = LOGS_DIR / "ai_run.jsonl"

BUILT_IN_RULES = [
    {"rule_name": "no_missing_prices",
     "condition": "df['price_eur_mwh'].notna().all()",
     "description": "Prices must not be missing"},
    {"rule_name": "price_within_exchange_limits",
     "condition": "(df['price_eur_mwh'] >= -500).all() and (df['price_eur_mwh'] <= 4000).all()",
     "description": "Prices within the harmonised day-ahead limits"},
    {"rule_name": "load_positive",
     "condition": "(df['load_mw'] > 0).all()",
     "description": "Load must be positive"},
    {"rule_name": "wind_non_negative",
     "condition": "(df['wind_mw'] >= 0).all()",
     "description": "Wind generation cannot be negative"},
    {"rule_name": "solar_near_zero_at_night",
     "condition": "df.loc[df.index.hour.isin([0, 1, 2, 3, 23]), 'solar_mw'].max() < 250",
     "description": "Solar output between 23:00 and 04:00 stays below 250 MW (metering noise only)"},
]


def _log_call(prompt: str, response: str, latency: float, tokens: int, status: str) -> None:
    entry = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "model": GROQ_MODEL,
        "prompt": prompt,
        "response": response or "",
        "latency_s": round(latency, 2),
        "tokens": tokens,
        "status": status,
    }
    with open(LOG_FILE, "a") as f:
        f.write(json.dumps(entry) + "\n")


def call_llm(prompt: str, max_retries: int = 2) -> str | None:
    """Return the model's answer, or None when no key is set or the call fails."""
    if not GROQ_API_KEY:
        return None

    from groq import Groq
    client = Groq(api_key=GROQ_API_KEY)
    for attempt in range(max_retries + 1):
        start = time.time()
        try:
            response = client.chat.completions.create(
                model=GROQ_MODEL,
                messages=[{"role": "user", "content": prompt}],
                temperature=GROQ_TEMPERATURE,
                max_tokens=1000,
            )
            text = response.choices[0].message.content
            tokens = response.usage.total_tokens if response.usage else 0
            _log_call(prompt, text, time.time() - start, tokens, "success")
            return text
        except Exception as exc:
            _log_call(prompt, str(exc), time.time() - start, 0, "error")
            logger.error(f"LLM call failed (attempt {attempt + 1}): {exc}")
            time.sleep(1)
    return None


def propose_rules(df: pd.DataFrame) -> tuple[list[dict], str]:
    """Ask the LLM for validation rules; fall back to the built-in set."""
    schema = "\n".join(
        f"  - {col}: {df[col].dtype}, range [{df[col].min():.1f}, {df[col].max():.1f}]"
        for col in df.columns
    )
    prompt = f"""You are checking an hourly electricity market dataset for Germany/Luxembourg.
Propose 5 validation rules as JSON. Rules must hold for physical or market reasons,
not merely restate the observed minimum and maximum.

Schema (columns, types, observed ranges):
{schema}

Sample rows:
{df.head(3).to_string()}

Return ONLY a JSON array of objects with fields:
- "rule_name": short name
- "condition": a single Python expression on a pandas DataFrame called df that evaluates to True when the rule holds
- "description": one-line explanation
"""
    response = call_llm(prompt)
    if response:
        try:
            rules = json.loads(response[response.find("["):response.rfind("]") + 1])
            if rules and all("condition" in r and "rule_name" in r for r in rules):
                return rules, GROQ_MODEL
        except (json.JSONDecodeError, ValueError) as exc:
            logger.warning(f"Could not parse the LLM's rules: {exc}")
    return BUILT_IN_RULES, "built-in rule set"


def execute_rules(df: pd.DataFrame, rules: list[dict], source: str) -> str:
    """Run each rule and report the outcome.

    The expressions may come from a language model, so they are evaluated
    without builtins and with access to the data frame, pandas and numpy only.
    Expressions that reach for dunder attributes or imports are refused.
    """
    namespace = {"__builtins__": {}, "df": df, "pd": pd, "np": np}
    rows, passed = [], 0
    for rule in rules:
        condition = str(rule.get("condition", ""))
        if "__" in condition or "import" in condition:
            status = "REFUSED"
        else:
            try:
                result = eval(condition, namespace)  # noqa: S307
                if isinstance(result, (pd.Series, pd.DataFrame)):
                    result = bool(np.all(result.values))
                status = "PASS" if result else "FAIL"
            except Exception:
                status = "ERROR"
        passed += status == "PASS"
        rows.append(f"| {rule.get('rule_name', '?')} | {status} | {rule.get('description', '')} |")

    logger.info(f"Extra rule checks ({source}): {passed}/{len(rules)} passed")
    return "\n".join([
        "",
        "",
        "## Extra rule checks",
        "",
        f"Rules from: {source}. {passed} of {len(rules)} passed.",
        "",
        "| Rule | Result | Description |",
        "|------|--------|-------------|",
        *rows,
        "",
    ])


def daily_commentary(df: pd.DataFrame) -> str:
    """Three or four sentences on the last day of data, from computed numbers only."""
    last, prev = df.tail(24), df.iloc[-48:-24]
    numbers = {
        "avg_price": round(float(last["price_eur_mwh"].mean()), 1),
        "avg_price_previous_day": round(float(prev["price_eur_mwh"].mean()), 1),
        "min_price": round(float(last["price_eur_mwh"].min()), 1),
        "max_price": round(float(last["price_eur_mwh"].max()), 1),
        "negative_price_hours": int((last["price_eur_mwh"] < 0).sum()),
        "avg_wind_mw": round(float(last["wind_mw"].mean())),
        "avg_wind_mw_previous_day": round(float(prev["wind_mw"].mean())),
        "avg_solar_mw": round(float(last["solar_mw"].mean())),
        "avg_load_mw": round(float(last["load_mw"].mean())),
        "avg_load_mw_previous_day": round(float(prev["load_mw"].mean())),
    }
    prompt = f"""Write 3-4 sentences on the DE-LU day-ahead power price for {last.index[-1].date()},
using ONLY these numbers. Do not introduce any other figure.

{json.dumps(numbers, indent=2)}"""
    response = call_llm(prompt)
    if not response:
        return ""
    return (f"\n## Commentary on the last day ({GROQ_MODEL})\n\n{response.strip()}\n\n"
            f"Numbers given to the model: `{json.dumps(numbers)}`\n")


def run_llm_data_checks(df: pd.DataFrame) -> None:
    """Phase 1 add-on: extra validation rules and, with a key, a short commentary."""
    logger.info("Extra rule checks...")
    rules, source = propose_rules(df)
    report = execute_rules(df, rules, source) + daily_commentary(df)
    with open(OUTPUT_DIR / "data_qa_report.md", "a") as f:
        f.write(report)
    if not GROQ_API_KEY:
        logger.info("GROQ_API_KEY not set: built-in rules used, written notes skipped")


def run_llm_model_notes(base: dict) -> None:
    """Phase 3 add-on: feature explanations and a comment on the metrics."""
    if not GROQ_API_KEY:
        return

    m = base["metrics"]
    top = "\n".join(f"  {i}. {name} ({share:.1f}% of gain)"
                    for i, (name, share) in enumerate(base["importance"].head(10).items(), 1))
    features = call_llm(f"""These are the ten most important features of a LightGBM model that forecasts
hourly German day-ahead electricity prices. For each, give one sentence (at most 25 words)
on why it matters, in terms of the merit order, weather-driven supply or demand.
Suffixes: lag_48h = value 48 hours earlier, 7d = past seven days.

{top}

Return a numbered list in the same order.""")

    metrics = "\n".join([
        f"- MAE: {m['lgbm_mae']:.2f} EUR/MWh (seasonal naive: {m['naive_mae']:.2f})",
        f"- RMSE: {m['lgbm_rmse']:.2f} EUR/MWh",
        f"- Direction accuracy vs same hour yesterday: {m['direction_accuracy']:.1f}%",
        f"- 90% interval coverage: {m['pi_coverage']:.1f}%",
        f"- Peak-hour MAE: {m['peak_mae']:.2f}, off-peak MAE: {m['offpeak_mae']:.2f}",
        f"- MAE in negative-price hours: {m['negative_mae']:.2f} ({m['negative_hours']} hours)",
        f"- Calm-day MAE: {m['calm_day_mae']:.2f}, volatile-day MAE: {m['volatile_day_mae']:.2f}",
    ])
    diagnosis = call_llm(f"""Review these out-of-sample metrics of a German day-ahead power price model
(LightGBM, {TEST_DAYS}-day walk-forward, {base['n_features']} features, no forecasts of the delivery day).
In 4-5 sentences say where it does well, where it struggles, and name one specific data source
that would help. Use only the numbers given.

{metrics}""")

    parts = []
    if features:
        parts.append(f"\n# Notes written by {GROQ_MODEL}\n\n## Feature explanations\n\n{features.strip()}\n")
    if diagnosis:
        parts.append(f"\n## Comment on the metrics\n\n{diagnosis.strip()}\n")
    if parts:
        with open(OUTPUT_DIR / "model_results.md", "a") as f:
            f.write("".join(parts))
        logger.info("LLM notes appended to outputs/model_results.md")
