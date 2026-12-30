"""
DE-LU day-ahead power price forecasting.

Usage:
    python3 main.py

Phase 1  Data        Load the hourly dataset from SMARD (prices, load,
                     generation, day-ahead forecasts) and check it.
Phase 2  Forecast    Build features that respect the auction deadline, run the
                     walk-forward validation, calibrate prediction intervals.
Phase 3  Products    Roll hourly forecasts up into base and peak products and
                     measure how well the forecast picks cheap and dear hours.

An optional language-model step adds extra data checks and written notes when
GROQ_API_KEY is set. Nothing else depends on it.
"""
import logging
import sys
import time

from src.config import LOGS_DIR

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(LOGS_DIR / "pipeline.log", mode="w"),
    ],
)
logger = logging.getLogger("main")


def main():
    start_time = time.time()
    logger.info("=" * 60)
    logger.info("DE-LU DAY-AHEAD PRICE FORECASTING")
    logger.info("=" * 60)

    # --- Phase 1: data ---
    from src.ingest import run_ingestion
    from src.quality import run_quality
    from src.ai_qa import run_llm_data_checks

    df = run_ingestion()
    run_quality(df)
    run_llm_data_checks(df)

    # --- Phase 2: forecast ---
    from src.features import build_features
    from src.forecast import run_forecast

    results = run_forecast(build_features(df))

    # --- Phase 3: products ---
    from src.curve_view import run_curve_translation
    from src.ai_qa import run_llm_model_notes
    from src.figures import generate_figures
    from src.dashboard import write_dashboard_data

    products = run_curve_translation(results)
    run_llm_model_notes(results["base"])
    generate_figures(df, results)
    write_dashboard_data(df, results, products)

    logger.info("=" * 60)
    logger.info(f"DONE in {time.time() - start_time:.0f}s. Reports are in outputs/")
    logger.info("=" * 60)


if __name__ == "__main__":
    main()
