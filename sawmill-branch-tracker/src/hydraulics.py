"""Local Ashley Drive hydraulic rating curve (Manning's open-channel velocity & discharge)."""
from __future__ import annotations

import math
from . import config


def estimate_flow(
    stage_ft: float,
    manning_k: float = config.MANNING_K,
    calibrated: bool = config.MANNING_CALIBRATED,
) -> dict:
    """Compute cross-sectional area, hydraulic radius, water speed, and discharge at Ashley Drive."""
    depth_ft = max(0.05, float(stage_ft) - config.CHANNEL_BED_FT)
    b = config.CHANNEL_BOTTOM_WIDTH_FT
    z = config.CHANNEL_SIDE_SLOPE

    # Trapezoidal cross-section geometry
    area_sqft = (b + z * depth_ft) * depth_ft
    wetted_perim_ft = b + 2.0 * depth_ft * math.sqrt(1.0 + z * z)
    hydraulic_radius_ft = area_sqft / wetted_perim_ft if wetted_perim_ft > 0 else 0.0

    # Manning's velocity: V = K * R_h^(2/3)
    velocity_fps = manning_k * (hydraulic_radius_ft ** (2.0 / 3.0))
    velocity_mph = velocity_fps * 0.681818

    # Discharge Q = A * V (cubic feet per second & gallons per second)
    discharge_cfs = area_sqft * velocity_fps
    discharge_gps = discharge_cfs * 7.48052

    if velocity_mph < 0.75:
        flow_label = "Gentle / Baseflow Drift"
    elif velocity_mph < 1.75:
        flow_label = "Steady Moderate Current"
    elif velocity_mph < 2.75:
        flow_label = "Swift Runoff Current"
    else:
        flow_label = "Fast High-Energy Surge"

    return {
        "depth_ft": round(depth_ft, 2),
        "area_sqft": round(area_sqft, 1),
        "hydraulic_radius_ft": round(hydraulic_radius_ft, 2),
        "velocity_fps": round(velocity_fps, 2),
        "velocity_mph": round(velocity_mph, 2),
        "discharge_cfs": round(discharge_cfs, 1),
        "discharge_gps": round(discharge_gps, 0),
        "flow_label": flow_label,
        "manning_k": round(manning_k, 4),
        "calibrated": calibrated,
    }


def solve_k_from_float_test(
    bridge_width_ft: float,
    transit_seconds: float,
    stage_ft: float,
    surface_to_mean_factor: float = 0.85,
) -> dict:
    """Calibrate site conveyance constant K from a bridge surface-float timing test."""
    if bridge_width_ft <= 0 or transit_seconds <= 0:
        raise ValueError("Bridge width and transit seconds must be positive.")

    surface_fps = bridge_width_ft / transit_seconds
    mean_fps = surface_fps * surface_to_mean_factor

    depth_ft = max(0.05, float(stage_ft) - config.CHANNEL_BED_FT)
    b = config.CHANNEL_BOTTOM_WIDTH_FT
    z = config.CHANNEL_SIDE_SLOPE
    area_sqft = (b + z * depth_ft) * depth_ft
    wetted_perim_ft = b + 2.0 * depth_ft * math.sqrt(1.0 + z * z)
    rh = area_sqft / wetted_perim_ft

    new_k = mean_fps / (rh ** (2.0 / 3.0))
    return {
        "surface_fps": round(surface_fps, 2),
        "mean_fps": round(mean_fps, 2),
        "mean_mph": round(mean_fps * 0.681818, 2),
        "hydraulic_radius_ft": round(rh, 2),
        "new_manning_k": round(new_k, 4),
    }
