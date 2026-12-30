"""
Configuration for the DE-LU day-ahead power price forecasting pipeline.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# --- Paths ---
ROOT_DIR = Path(__file__).parent.parent
DATA_DIR = ROOT_DIR / "data"
RAW_DIR = DATA_DIR / "raw"
REFERENCE_DIR = DATA_DIR / "reference"
PROCESSED_DIR = DATA_DIR / "processed"
OUTPUT_DIR = ROOT_DIR / "outputs"
FIGURES_DIR = OUTPUT_DIR / "figures"
LOGS_DIR = ROOT_DIR / "logs"
DASHBOARD_DIR = ROOT_DIR / "docs"

for d in [RAW_DIR, PROCESSED_DIR, FIGURES_DIR, LOGS_DIR, DASHBOARD_DIR]:
    d.mkdir(parents=True, exist_ok=True)

# --- Market ---
MARKET = "DE-LU"                 # Germany-Luxembourg bidding zone
TIMEZONE = "Europe/Berlin"       # market time (CET in winter, CEST in summer)

# --- Data source: SMARD, the Bundesnetzagentur's market data platform ---
SMARD_BASE_URL = "https://www.smard.de/app/chart_data"
SMARD_REGION = "DE-LU"

# Column -> SMARD filter ids. Several ids are summed (onshore + offshore wind).
SMARD_SERIES = {
    "price_eur_mwh": [4169],             # day-ahead price
    "load_mw": [410],                    # realised grid load
    "wind_mw": [4067, 1225],             # realised wind onshore + offshore
    "solar_mw": [4068],                  # realised photovoltaics
    "gas_mw": [4071],                    # realised gas-fired generation
    "load_forecast_mw": [411],           # day-ahead load forecast
    "wind_forecast_mw": [123, 3791],     # day-ahead wind forecast, onshore + offshore
    "solar_forecast_mw": [125],          # day-ahead photovoltaics forecast
}

# --- Date range: first delivery day and the day after the last one ---
START_DATE = "2023-01-01"
END_DATE = "2026-12-01"

# --- Validation ---
TRAIN_MIN_DAYS = 365       # minimum history before the first forecast
TEST_DAYS = 365            # test period: the last 365 delivery days
CALIB_DAYS = 28            # days of earlier forecasts used to calibrate intervals
INTERVAL_COVERAGE = 0.90   # nominal coverage of the prediction interval
SPREAD_HOURS = 4           # hours bought and sold per day in the hour-selection test
WALK_FORWARD_WORKERS = 4   # delivery days fitted in parallel

LGBM_PARAMS = {
    "n_estimators": 500,
    "learning_rate": 0.05,
    "max_depth": 6,
    "num_leaves": 31,
    "min_child_samples": 20,
    "subsample": 0.8,
    "subsample_freq": 1,
    "colsample_bytree": 0.8,
    "random_state": 42,
    "n_jobs": 1,           # one thread per model; days run in parallel instead
    "verbose": -1,
}

# --- Optional language-model step ---
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
GROQ_MODEL = "llama-3.3-70b-versatile"
GROQ_TEMPERATURE = 0.2

# --- Data quality bounds ---
PRICE_MIN = -500       # €/MWh, harmonised day-ahead minimum
PRICE_MAX = 4000       # €/MWh, harmonised day-ahead maximum
LOAD_MIN = 25000       # MW
LOAD_MAX = 85000       # MW
WIND_SOLAR_MIN = 0     # MW
WIND_SOLAR_MAX = 100000  # MW
