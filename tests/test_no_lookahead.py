"""
Checks that the forecast for delivery day D uses nothing published after the
day-ahead auction closes at 12:00 on D-1, and that the interval calibration
only looks backwards.

Run with:  python -m pytest
"""
import numpy as np
import pandas as pd
import pytest

from src.features import (
    BASE_FEATURES, FORECAST_FEATURES, FUNDAMENTAL_FEATURES, TARGET,
    build_features, peak_mask,
)
from src.forecast import conformalize

MEASURED = ["load_mw", "wind_mw", "solar_mw", "gas_mw"]
TSO_FORECASTS = ["wind_forecast_mw", "solar_forecast_mw", "load_forecast_mw"]


@pytest.fixture
def raw():
    rng = np.random.default_rng(0)
    index = pd.date_range("2025-01-01", "2025-02-15 23:00", freq="h", tz="Europe/Berlin")
    data = {TARGET: rng.normal(80, 30, len(index))}
    for col in MEASURED + TSO_FORECASTS:
        data[col] = rng.uniform(1_000, 50_000, len(index))
    return pd.DataFrame(data, index=index)


def _delivery_day(features, day):
    return features.loc[features.index.normalize() == day]


def test_base_features_ignore_everything_after_the_auction(raw):
    day = pd.Timestamp("2025-02-10", tz="Europe/Berlin")
    gate_closure = day - pd.Timedelta(hours=12)          # 12:00 on D-1

    changed = raw.copy()
    late = changed.index >= gate_closure
    changed.loc[late, MEASURED + TSO_FORECASTS] = 999_999.0   # not yet measured or published
    changed.loc[changed.index >= day, TARGET] = 999_999.0     # the prices being forecast

    before = _delivery_day(build_features(raw), day)[BASE_FEATURES]
    after = _delivery_day(build_features(changed), day)[BASE_FEATURES]
    pd.testing.assert_frame_equal(before, after)


def test_tso_forecast_features_only_read_the_delivery_hour(raw):
    day = pd.Timestamp("2025-02-10", tz="Europe/Berlin")
    changed = raw.copy()
    changed.loc[changed.index >= day + pd.Timedelta(days=1), TSO_FORECASTS] = 999_999.0

    before = _delivery_day(build_features(raw), day)[FORECAST_FEATURES]
    after = _delivery_day(build_features(changed), day)[FORECAST_FEATURES]
    pd.testing.assert_frame_equal(before, after)


def test_measured_fundamentals_are_lagged_at_least_two_days(raw):
    day = pd.Timestamp("2025-02-10", tz="Europe/Berlin")
    changed = raw.copy()
    changed.loc[changed.index >= day - pd.Timedelta(days=1), MEASURED] = 999_999.0

    before = _delivery_day(build_features(raw), day)[FUNDAMENTAL_FEATURES]
    after = _delivery_day(build_features(changed), day)[FUNDAMENTAL_FEATURES]
    pd.testing.assert_frame_equal(before, after)


def test_peak_hours_are_weekdays_eight_to_twenty():
    index = pd.date_range("2025-02-07", "2025-02-08 23:00", freq="h", tz="Europe/Berlin")
    peak = peak_mask(index)
    friday = peak[index.dayofweek == 4]
    assert list(friday[friday].index.hour) == list(range(8, 20))
    assert not peak[index.dayofweek == 5].any()          # Saturday


def test_interval_calibration_only_looks_backwards():
    rng = np.random.default_rng(1)
    index = pd.date_range("2025-03-01", periods=24 * 12, freq="h", tz="Europe/Berlin")
    oos = pd.DataFrame({
        "actual": rng.normal(80, 30, len(index)),
        "lo_raw": 60.0,
        "hi_raw": 100.0,
    }, index=index)

    result = conformalize(oos, calib_days=5, coverage=0.9)
    assert len(result) == 24 * 7                          # first five days only calibrate

    # Changing the outcomes of the last day must not move that day's band.
    changed = oos.copy()
    last_day = changed.index.normalize() == changed.index.normalize().max()
    changed.loc[last_day, "actual"] = 10_000.0
    result_changed = conformalize(changed, calib_days=5, coverage=0.9)
    pd.testing.assert_series_equal(result.loc[last_day[-len(result):], "lo"],
                                   result_changed.loc[last_day[-len(result):], "lo"])
    assert (result["hi"] >= result["lo"]).all()
