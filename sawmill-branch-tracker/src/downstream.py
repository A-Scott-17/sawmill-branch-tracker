"""Downstream gauge correlation: crest-to-crest wave speed & travel time."""
from __future__ import annotations

import logging
import pandas as pd

from . import config, usgs_client

log = logging.getLogger(__name__)


def compute_wave_speed(
    upstream_storms: pd.DataFrame,
    downstream_site: str = config.DOWNSTREAM_SITE,
    distance_mi: float = config.DOWNSTREAM_DISTANCE_MI,
) -> dict:
    # Correlate stream gauge with storm data
    if not downstream_site:
        return {
            "configured": False,
            "note": "Set SAWMILL_DOWNSTREAM_SITE in config.py to enable live crest-to-crest speed tracking.",
        }

    if upstream_storms.empty:
        return {"configured": True, "site": downstream_site, "distance_mi": distance_mi, "events": []}

    session = usgs_client.make_session()
    matches = []

    # Check up to 8 most recent significant storms
    recent_storms = upstream_storms.head(8)
    for _, st_row in recent_storms.iterrows():
        t_up = st_row["peak_ts"]
        win_start = t_up - pd.Timedelta(hours=1)
        win_end = t_up + pd.Timedelta(hours=12)
        try:
            ds = usgs_client.fetch_range(
                downstream_site, config.STAGE_PARAM, "stage_ft", win_start, win_end, "mean", session
            )
        except Exception as e:
            log.warning("Downstream fetch failed for %s: %s", downstream_site, e)
            continue

        if ds.empty:
            continue

        t_down = ds["stage_ft"].idxmax()
        lag_hr = (t_down - t_up).total_seconds() / 3600.0
        # Only count plausible downstream travel times (15 min to 10 hrs)
        if 0.25 <= lag_hr <= 10.0:
            speed_mph = round(distance_mi / lag_hr, 2)
            matches.append({
                "upstream_peak_ts": t_up.isoformat(),
                "downstream_peak_ts": t_down.isoformat(),
                "travel_min": round(lag_hr * 60.0, 0),
                "speed_mph": speed_mph,
            })

    avg_speed = round(sum(m["speed_mph"] for m in matches) / len(matches), 2) if matches else None
    avg_travel_min = round(sum(m["travel_min"] for m in matches) / len(matches), 0) if matches else None

    return {
        "configured": True,
        "site": downstream_site,
        "distance_mi": distance_mi,
        "avg_speed_mph": avg_speed,
        "avg_travel_min": avg_travel_min,
        "sample_count": len(matches),
        "recent_matches": matches[:5],
    }
