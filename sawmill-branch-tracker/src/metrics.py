"""Pure functions that turn raw readings into dashboard numbers."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import config


@dataclass(frozen=True)
class TrailStatus:
    label: str
    color: str
    detail: str


def trail_status(stage_ft: float) -> TrailStatus:
    if stage_ft >= config.TRAIL_OVERTOP_FT:
        return TrailStatus("Underpass / Boardwalk Flooded", "#c62828",
                           "Water is over the trail in low sections. Avoid.")
    if stage_ft >= config.TRAIL_LOW_SPOT_FT:
        return TrailStatus("Low-Spot Puddles", "#ef8f00",
                           "Expect standing water in low spots.")
    return TrailStatus("Dry & Clear", "#2e7d32", "Canal is well within its banks.")


def rate_of_change(gauge: pd.DataFrame, n_points: int = 4, max_span_min: int = 75) -> float | None:
    # Linear slope ft/hr over last n_points readings (default 4 = 45 min of 15 min dat.)
    # Return None if there aren't enough contiguous points to be meaningful
    w = gauge["stage_ft"].tail(n_points)
    if len(w) < 3:
        return None
    span_min = (w.index[-1] - w.index[0]).total_seconds() / 60
    if span_min > max_span_min:
        return None
    t_hr = (w.index - w.index[0]).total_seconds() / 3600
    return float(np.polyfit(np.asarray(t_hr), w.to_numpy(dtype=float), 1)[0])


def classify_rate(rate: float | None) -> str:
    if rate is None:
        return "Not enough data"
    if rate >= config.FLASH_RISE_FT_HR:
        return "Flash rise"
    if rate <= config.RECEDING_FT_HR:
        return "Receding"
    if rate > 0.05:
        return "Rising slowly"
    return "Steady"


def baseflow_estimate(gauge: pd.DataFrame, min_points: int = 96 * 3) -> tuple[float, str]:
    """Baseflow = 10th percentile of recent stage; falls back to the configured range midpoint."""
    if len(gauge) >= min_points:
        return float(gauge["stage_ft"].quantile(0.10)), "10th percentile of recent stage"
    lo, hi = config.BASEFLOW_RANGE_FT
    return (lo + hi) / 2, "configured normal range"


def data_age(gauge: pd.DataFrame, now: pd.Timestamp | None = None) -> pd.Timedelta:
    now = now or pd.Timestamp.now(tz="UTC")
    return now - gauge.index[-1]


def hourly_rain_rate(rain: pd.DataFrame) -> pd.Series:
    """Hourly totals (inches) - numerically equal to in/hr for each clock hour."""
    if rain.empty:
        return pd.Series(dtype="float64")
    return rain["precip_in"].resample("1h").sum(min_count=1).dropna() 