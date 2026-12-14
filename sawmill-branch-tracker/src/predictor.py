"""Phase 4: Antecedent Precipitation Index (API), peak-stage modeling, and flood score."""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge

from . import config


def compute_api(rain: pd.DataFrame, decay: float = 0.85, lookback_days: int = 7) -> float:
    """Calculate 7-day Antecedent Precipitation Index (inches) with daily decay."""
    if rain.empty:
        return 0.0
    end = rain.index[-1]
    start = end - pd.Timedelta(days=lookback_days)
    recent = rain[rain.index >= start]
    if recent.empty:
        return 0.0

    daily = recent["precip_in"].resample("1D").sum().fillna(0.0)
    api = 0.0
    for val in daily.values:
        api = decay * api + float(val)
    return round(api, 2)


def classify_saturation(api_in: float) -> tuple[str, str]:
    """Return (label, description) for current watershed soil moisture."""
    if api_in >= 2.0:
        return "Saturated", "Ground is waterlogged; rainfall converts rapidly into canal runoff."
    if api_in >= 0.85:
        return "Damp", "Moderate soil moisture; heavy bursts will trigger steady rises."
    return "Dry", "Dry watershed soil can absorb light-to-moderate showers."


def predict_peak_stage(
    current_stage_ft: float,
    api_in: float,
    qpf_24h_in: float,
    storms: pd.DataFrame,
) -> tuple[float, str]:
    """Estimate peak stage over the next 24h using historical storms + Ridge regression."""
    if qpf_24h_in <= 0.02:
        return round(current_stage_ft, 2), "No significant rain forecast"

    valid = storms.dropna(subset=["total_rain_in", "net_rise_ft"]) if not storms.empty else pd.DataFrame()
    valid = valid[valid["total_rain_in"] > 0.05] if not valid.empty else valid

    if len(valid) >= 6:
        X = valid[["total_rain_in", "baseline_ft"]].fillna(current_stage_ft).to_numpy(dtype=float)
        y = valid["net_rise_ft"].to_numpy(dtype=float)
        model = Ridge(alpha=1.0)
        model.fit(X, y)
        est_rise = float(model.predict([[qpf_24h_in, current_stage_ft]])[0])

        # Adjust slightly for antecedent soil moisture
        wetness_mult = 1.0 + min(0.35, max(-0.15, (api_in - 0.8) * 0.15))
        predicted_rise = max(0.0, est_rise * wetness_mult)
        method = f"Ridge regression ({len(valid)} cataloged storms)"
    else:
        # Empirical coastal-plain fallback (~1.35 ft rise per inch of rain when damp)
        wetness_mult = 1.0 + min(0.4, api_in * 0.15)
        predicted_rise = qpf_24h_in * 1.35 * wetness_mult
        method = "Empirical runoff ratio"

    peak = round(current_stage_ft + predicted_rise, 2)
    return peak, method


def flood_potential_score(
    current_stage_ft: float,
    predicted_peak_ft: float,
    api_in: float,
    qpf_24h_in: float,
) -> dict:
    """Compute a 0-100 Flood Potential Score and user-friendly risk tier."""
    # Stage proximity (0-45 pts)
    stage_ratio = np.clip((predicted_peak_ft - 3.0) / (config.TRAIL_OVERTOP_FT - 3.0), 0.0, 1.2)
    stage_pts = float(stage_ratio) * 40.0

    # Incoming 24h QPF (0-35 pts)
    rain_pts = float(np.clip(qpf_24h_in / 3.0, 0.0, 1.0)) * 35.0

    # Soil saturation API (0-20 pts)
    api_pts = float(np.clip(api_in / 2.5, 0.0, 1.0)) * 20.0

    score = int(round(np.clip(stage_pts + rain_pts + api_pts, 0, 100)))


    if predicted_peak_ft >= config.TRAIL_OVERTOP_FT or score >= 75:
        tier, color = "Trail Flooding Likely", "#c62828"
    elif predicted_peak_ft >= config.TRAIL_LOW_SPOT_FT or score >= 50:
        tier, color = "Elevated / Puddle Risk", "#ef6c00"
    elif score >= 25:
        tier, color = "Moderate Watch", "#fbc02d"
    else:
        tier, color = "Low Risk", "#2e7d32"

    return {"score": score, "tier": tier, "color": color} 