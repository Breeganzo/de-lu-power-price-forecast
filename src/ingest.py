"""
Phase 1 (part 1): data ingestion.

All series come from SMARD (www.smard.de), the electricity market data
platform of the Bundesnetzagentur, the German federal network regulator. SMARD
republishes the figures the transmission system operators report to the
ENTSO-E Transparency Platform. It needs no account or key, and the data is
licensed CC BY 4.0 ("Bundesnetzagentur | SMARD.de").

SMARD serves each series as one small JSON file per week:

  index of week starts   {base}/{filter}/{region}/index_hour.json
  one week, hourly       {base}/{filter}/{region}/{filter}_{region}_hour_{week}.json

Timestamps are milliseconds since the epoch (UTC); quantities are MWh per
hour, i.e. average MW. Everything is cached as CSV in data/raw/, so a rerun
needs no network access.

Why not the ENTSO-E API directly: its day-ahead price document for DE-LU
returns several overlapping series (hourly and quarter-hourly products). The
first version of this project read it as one series and ended up with mixed
prices. The comparison in quality.py against data/reference/ documents that.
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

from src.config import (
    END_DATE, PROCESSED_DIR, RAW_DIR, SMARD_BASE_URL, SMARD_REGION,
    SMARD_SERIES, START_DATE, TIMEZONE,
)

logger = logging.getLogger(__name__)

WEEK_MS = 7 * 24 * 3600 * 1000


def _get_json(url: str) -> dict:
    """GET a SMARD JSON document, retrying on dropped connections."""
    for attempt in range(5):
        try:
            resp = requests.get(url, timeout=60)
            if resp.status_code == 200:
                return resp.json()
            logger.warning(f"SMARD HTTP {resp.status_code} (attempt {attempt + 1})")
        except requests.exceptions.RequestException as exc:
            logger.warning(f"SMARD request failed (attempt {attempt + 1}): {exc}")
        time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"SMARD request failed: {url}")


def fetch_smard(filter_id: int, start_date: str = START_DATE, end_date: str = END_DATE) -> pd.Series:
    """One SMARD series, hourly, in market time, from start_date up to end_date (exclusive).

    Hours SMARD has not published yet come back as missing values.
    """
    base = f"{SMARD_BASE_URL}/{filter_id}/{SMARD_REGION}"
    start = pd.Timestamp(start_date, tz=TIMEZONE)
    end = pd.Timestamp(end_date, tz=TIMEZONE)
    start_ms, end_ms = start.value // 10**6, end.value // 10**6

    weeks = [w for w in _get_json(f"{base}/index_hour.json")["timestamps"]
             if w + WEEK_MS + 3_600_000 > start_ms and w < end_ms]
    urls = [f"{base}/{filter_id}_{SMARD_REGION}_hour_{w}.json" for w in weeks]
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [row for doc in pool.map(_get_json, urls) for row in doc["series"]]

    df = pd.DataFrame(rows, columns=["ms", "value"]).drop_duplicates("ms")
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    index = pd.to_datetime(df["ms"], unit="ms", utc=True).dt.tz_convert(TIMEZONE)
    series = pd.Series(df["value"].values, index=pd.DatetimeIndex(index, name="timestamp"))
    series = series.sort_index()
    return series[(series.index >= start) & (series.index < end)]


def fetch_column(column: str, start_date: str = START_DATE, end_date: str = END_DATE) -> pd.Series:
    """Download one dataset column, summing its SMARD filters (e.g. onshore + offshore wind)."""
    parts = [fetch_smard(f, start_date, end_date) for f in SMARD_SERIES[column]]
    series = parts[0] if len(parts) == 1 else sum(parts[1:], parts[0])
    series.name = column
    return series


def load_series(column: str) -> pd.Series:
    """Read a series from the cache, or download and cache it."""
    path = RAW_DIR / f"smard_{column}.csv"
    if path.exists():
        df = pd.read_csv(path)
        index = pd.to_datetime(df["timestamp"], utc=True).dt.tz_convert(TIMEZONE)
        series = pd.Series(df[column].values, index=pd.DatetimeIndex(index, name="timestamp"))
        logger.info(f"  {column}: {len(series)} rows from cache")
        return series

    series = fetch_column(column)
    series.reset_index().to_csv(path, index=False)
    logger.info(f"  {column}: {len(series)} rows downloaded (SMARD filter {SMARD_SERIES[column]})")
    return series


def run_ingestion() -> pd.DataFrame:
    """Load all series, align them on the hourly index and save a parquet copy."""
    logger.info("=" * 60)
    logger.info("PHASE 1a: DATA INGESTION")
    logger.info("=" * 60)
    logger.info(f"Bidding zone {SMARD_REGION}, {START_DATE} up to {END_DATE}, source SMARD")

    df = pd.DataFrame({column: load_series(column) for column in SMARD_SERIES})
    df["wind_solar_mw"] = df["wind_mw"] + df["solar_mw"]

    # Keep hours where the price and the measured fundamentals all exist.
    core = ["price_eur_mwh", "load_mw", "wind_mw", "solar_mw", "gas_mw"]
    n_before = len(df)
    df = df.dropna(subset=core)
    logger.info(f"Hourly dataset: {len(df)} rows ({n_before - len(df)} incomplete hours dropped)")
    logger.info(f"From {df.index.min()} to {df.index.max()}")

    df.to_parquet(PROCESSED_DIR / "de_lu_hourly.parquet")
    return df


if __name__ == "__main__":
    # python3 -m src.ingest            use the cache, download what is missing
    # python3 -m src.ingest --refresh  delete the cache and download everything again
    import sys

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if "--refresh" in sys.argv:
        for path in RAW_DIR.glob("smard_*.csv"):
            path.unlink()
        logger.info("Cache cleared, downloading from SMARD...")
    frame = run_ingestion()
    logger.info(f"Raw files: data/raw/smard_<series>.csv ({len(SMARD_SERIES)} files)")
    logger.info(f"Aligned table: data/processed/de_lu_hourly.parquet ({len(frame)} rows)")
