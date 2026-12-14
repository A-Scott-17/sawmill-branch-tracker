import numpy as np
import pandas as pd

from src import config, metrics, visuals


def frame(vals, start="2024-06-01T00:00Z", freq="15min"):
    idx = pd.date_range(start, periods=len(vals), freq=freq, tz="UTC", name="timestamp")
    return pd.DataFrame({"stage_ft": vals, "provisional": False}, index=idx)


def test_rate_of_change_rising_and_flat():
    assert abs(metrics.rate_of_change(frame([3.0, 3.1, 3.2, 3.3])) - 0.4) < 1e-9
    assert abs(metrics.rate_of_change(frame([3.0, 3.0, 3.0, 3.0]))) < 1e-9


def test_rate_of_change_gap_returns_none():
    g = frame([3.0, 3.1, 3.2, 3.3], freq="1h")
    assert metrics.rate_of_change(g) is None


def test_classify_and_trail_status():
    assert metrics.classify_rate(0.5) == "Flash rise"
    assert metrics.classify_rate(-0.2) == "Receding"
    assert metrics.classify_rate(None) == "Not enough data"
    assert metrics.trail_status(3.0).label == "Dry & Clear"
    assert metrics.trail_status(config.TRAIL_LOW_SPOT_FT).label == "Low-Spot Puddles"
    assert metrics.trail_status(config.TRAIL_OVERTOP_FT).label.startswith("Underpass")


def test_baseflow_fallback_and_percentile():
    lo, hi = config.BASEFLOW_RANGE_FT
    assert metrics.baseflow_estimate(frame([3.0] * 10))[0] == (lo + hi) / 2
    big = frame(list(np.linspace(3.0, 5.0, 400)))
    assert 3.0 <= metrics.baseflow_estimate(big)[0] < 3.4


def test_figures_build():
    for stage in (3.0, 7.5, 9.0):   # normal, over-trail, over-bank
        fig = visuals.canal_cross_section(stage, 3.0, record_high_ft=9.5, forecast_peak_ft=6.0)
        assert len(fig.data) == 4
    g = frame(list(np.linspace(3, 4, 200)))
    rain = pd.DataFrame({"precip_in": 0.02, "provisional": False}, index=g.index)
    assert len(visuals.hydrograph(g, rain).data) == 2
    assert len(visuals.hydrograph(g, rain.iloc[0:0]).data) == 1
