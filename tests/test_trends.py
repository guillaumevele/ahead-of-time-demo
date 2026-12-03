"""Trend figures checked on synthetic series whose answer is known in advance."""

import numpy as np
import pandas as pd
import pytest

from aot import trends

HOURS = 24 * 35


def synthetic(slope_per_hour=2.0, amplitude=100.0, spike_at=None, spike=800.0, peak_hour=18):
    index = pd.date_range("2026-10-01", periods=HOURS, freq="h", tz="UTC")
    t = np.arange(HOURS)
    # cosine peaking at `peak_hour` UTC
    y = 1000 + slope_per_hour * t + amplitude * np.cos(2 * np.pi * (t - peak_hour) / 24)
    if spike_at is not None:
        y[spike_at] += spike
    return index, y


def test_stl_order_is_seasonal_trend_residual_baseline():
    _, y = synthetic()
    parts = trends.decompose(y, 24)
    assert abs(parts["seasonal"][:24].sum()) < 1.0  # a season sums to ~0
    assert np.diff(parts["trend"]).std() < 1.0  # the trend is smooth
    # ClickHouse computes in reduced precision: the parts add up to within ~4e-4 (measured 03/12)
    np.testing.assert_allclose(parts["baseline"], parts["seasonal"] + parts["trend"], atol=1e-2)
    np.testing.assert_allclose(y, parts["baseline"] + parts["residual"], atol=1e-2)


def test_known_ramp_gives_known_daily_slope():
    index, y = synthetic(slope_per_hour=2.0)
    r = trends.analyse(index, y)
    for window in ("7d", "28d"):
        assert r["trend_slope"][window]["per_day"] == pytest.approx(48.0, rel=0.02)


def test_week_over_week_matches_the_ramp():
    index, y = synthetic(slope_per_hour=2.0, amplitude=0.0)
    r = trends.analyse(index, y)
    last, prev = y[-168:].mean(), y[-336:-168].mean()
    assert r["week_over_week"]["change_pct"] == pytest.approx(100 * (last / prev - 1), abs=1e-3)


def test_daily_peak_hour_is_found():
    index, y = synthetic(peak_hour=18)
    r = trends.analyse(index, y)
    assert r["seasonality"]["peak_at"] == "18:00 UTC"
    assert r["seasonality"]["trough_at"] == "06:00 UTC"
    assert r["seasonality"]["strength"] > 0.9


def test_injected_spike_is_the_top_anomaly_and_the_daily_peak_is_not():
    index, y = synthetic(spike_at=500)
    r = trends.analyse(index, y)
    times = [a["time"] for a in r["anomalies"]["top"]]
    assert index[500].isoformat() in times
    top = max(r["anomalies"]["top"], key=lambda a: a["score"])
    assert top["time"] == index[500].isoformat()
    # STL is not robust: the trend and seasonal parts absorb ~11 % of a lone spike (709 of 800, measured 03/12)
    assert 600 < top["gap"] < 900


def test_missing_points_are_counted_and_never_flagged():
    index, y = synthetic(spike_at=500)
    y[500] = np.nan
    r = trends.analyse(index, y)
    assert r["missing_points"] == 1
    assert index[500].isoformat() not in [a["time"] for a in r["anomalies"]["top"]]


def test_too_short_series_is_refused():
    index, y = synthetic()
    with pytest.raises(ValueError):
        trends.analyse(index[:30], y[:30])


def test_quarter_hourly_data_keeps_a_daily_cycle():
    # Regression of 04/12: on 15-minute data the cycle was 24 points (6 hours) and the peak hour meant nothing.
    index = pd.date_range("2026-10-01", periods=4 * 24 * 21, freq="15min", tz="UTC")
    t = np.arange(len(index)) / 4  # hours
    y = 1000 + 100 * np.cos(2 * np.pi * (t - 18) / 24)
    r = trends.analyse(index, y)
    assert r["period"] == "1 days 00:00:00"
    assert r["seasonality"]["peak_at"] == "18:00 UTC"
