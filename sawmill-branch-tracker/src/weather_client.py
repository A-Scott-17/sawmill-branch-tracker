"""Weather forecast client: NWS hourly QPF with Open-Meteo fallback."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

import pandas as pd
import requests

from . import config

log = logging.getLogger(__name__)


def _parse_iso_duration_hours(dur: str) -> float:
    """Parse ISO-8601 duration strings like 'PT1H', 'PT6H', 'P1D' into hours."""
    m = re.match(r"^P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?)?$", dur)
    if not m:
        return 1.0
    days = int(m.group(1) or 0)
    hours = int(m.group(2) or 0)
    mins = int(m.group(3) or 0)
    return max(0.25, days * 24.0 + hours + mins / 60.0)

def fetch_nws_qpf(hours_ahead: int = 48) -> pd.DataFrame:
    """Fetch hourly Quantitative Precipitation Forecast (inches) from NWS api.weather.gov."""
    headers = {"User-Agent": config.USER_AGENT, "Accept": "application/geo+json"}
    r_pt = requests.get(config.NWS_POINTS_URL, headers=headers, timeout=20)
    r_pt.raise_for_status()
    grid_url = r_pt.json()["properties"]["forecastGridData"]

    r_grid = requests.get(grid_url, headers=headers, timeout=20)
    r_grid.raise_for_status()
    qpf_values = (
        r_grid.json()
        .get("properties", {})
        .get("quantitativePrecipitation", {})
        .get("values", [])
    )

    now = pd.Timestamp.now(tz="UTC")
    cutoff = now + pd.Timedelta(hours=hours_ahead)
    rows = []

    for item in qpf_values:
        valid = item.get("validTime", "")
        val_mm = item.get("value")
        if val_mm is None or "/" not in valid:
            continue
        start_str, dur_str = valid.split("/", 1)
        start_ts = pd.Timestamp(start_str).tz_convert("UTC")
        span_hr = _parse_iso_duration_hours(dur_str)
        n_steps = max(1, int(round(span_hr)))
        per_hr_in = (float(val_mm) / 25.4) / n_steps

        for h in range(n_steps):
            ts = start_ts + pd.Timedelta(hours=h)
            if now - pd.Timedelta(hours=1) <= ts <= cutoff:
                rows.append((ts, round(per_hr_in, 4)))

    if not rows:
        return pd.DataFrame(columns=["qpf_in"]).rename_axis("timestamp")

    df = (
        pd.DataFrame(rows, columns=["timestamp", "qpf_in"])
        .drop_duplicates("timestamp", keep="last")
        .set_index("timestamp")
        .sort_index()
    )
    return df

def fetch_open_meteo_qpf(hours_ahead: int = 48) -> pd.DataFrame:
    """Fallback hourly precipitation forecast (inches) via Open-Meteo."""
    lat, lon = config.LAT_LON
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": "precipitation",
        "precipitation_unit": "inch",
        "timezone": "UTC",
        "forecast_days": max(1, (hours_ahead + 23) // 24),
    }
    r = requests.get(config.OPEN_METEO_URL, params=params, timeout=20)
    r.raise_for_status()
    hourly = r.json().get("hourly", {})
    times = hourly.get("time", [])
    precips = hourly.get("precipitation", [])

    now = pd.Timestamp.now(tz="UTC").floor("h")
    cutoff = now + pd.Timedelta(hours=hours_ahead)
    df = pd.DataFrame({
        "timestamp": pd.to_datetime(times, utc=True),
        "qpf_in": [float(p or 0.0) for p in precips],
    }).set_index("timestamp")
    return df[(df.index >= now) & (df.index <= cutoff)]


def get_forecast_qpf(hours_ahead: int = 48) -> tuple[pd.DataFrame, str]:
    """Return hourly forecast precipitation (in) and source label ('NWS' or 'Open-Meteo')."""
    try:
        df = fetch_nws_qpf(hours_ahead=hours_ahead)
        if not df.empty:
            return df, "NWS"
    except Exception as e:
        log.warning("NWS QPF fetch failed (%s); falling back to Open-Meteo", e)

    try:
        df = fetch_open_meteo_qpf(hours_ahead=hours_ahead)
        return df, "Open-Meteo"
    except Exception as e:
        log.warning("Open-Meteo QPF fetch failed (%s)", e)
        return pd.DataFrame(columns=["qpf_in"]).rename_axis("timestamp"), "Unavailable"
    