"""Phase 3: Automated storm events segmentation, hydrological lag, and all time records. """
from __future__ import annotations

import sqlite3
import numpy as np
import pandas as pd

from . import config, db

RISE_TRIGGER_FT = 0.75  # Rise above 24 hr rolling min to trigger storm start
RECEDE_TOLERANCE_FT = 0.25 # Within this margin of pre-storm baseline = ended
RECEDE_HOLD_HOURS = 6    # Must stay receded for this many hours to close event 

def detect_storms(gauge: pd.DataFrame, rain: pd.DataFrame) -> pd.DataFrame:
    """Segment cont. 15 min gauge & rain series into discrete storm event"""
    if gauge.empty:
        return pd.DataFrame()

    # Ensure regular 15-min grid for clean rolling windows
    g = gauge[["stage_ft"]].resample(config.FREQ).mean().interpolate(limit=4)
    r = rain[["precip_in"]].resample(config.FREQ).sum() if not rain.empty else pd.DataFrame(index=g.index, data={"precip_in": 0.0})
    df = g.join(r, how="left").fillna({"precip_in": 0.0})

    # Rolling 24-hour (96 intervals) minimum as local pre-storm baseline
    df["baseline"] = df["stage_ft"].rolling(96, min_periods=1).min()
    df["above_base"] = df["stage_ft"] - df["baseline"]

    # Hourly rolling rainfall sum for peak intensity
    df["rain_1hr"] = df["precip_in"].rolling(4, min_periods=1).sum()

    events = []
    in_storm = False
    start_ts = None
    pre_storm_base = 0.0
    recede_steps = 0
    hold_steps = RECEDE_HOLD_HOURS * 4

    for ts, row in df.iterrows():
        stage = row["stage_ft"]
        base = row["baseline"]

        if not in_storm:
            if (stage - base) >= RISE_TRIGGER_FT:
                in_storm = True
                # Look back 3 hours to capture the true onset of the rise
                lookback_ts = ts - pd.Timedelta(hours=3)
                window = df.loc[lookback_ts:ts]
                start_ts = window["stage_ft"].idxmin()
                pre_storm_base = float(df.loc[start_ts, "stage_ft"])
                recede_steps = 0
        else:
            if stage <= (pre_storm_base + RECEDE_TOLERANCE_FT):
                recede_steps += 1
                if recede_steps >= hold_steps:
                    end_ts = ts - pd.Timedelta(hours=RECEDE_HOLD_HOURS)
                    events.append(_summarize_event(df, start_ts, end_ts, pre_storm_base))
                    in_storm = False
                    recede_steps = 0
            else:
                recede_steps = 0

    # Capture an active/ongoing storm if series ends mid-event
    if in_storm and start_ts is not None:
        events.append(_summarize_event(df, start_ts, df.index[-1], pre_storm_base))

    return pd.DataFrame(events)


def _summarize_event(df: pd.DataFrame, start_ts: pd.Timestamp, end_ts: pd.Timestamp, baseline_ft: float) -> dict:
    seg = df.loc[start_ts:end_ts]
    # Include 6 hours prior to start_ts when measuring storm rainfall & lag time
    rain_window = df.loc[start_ts - pd.Timedelta(hours=6):end_ts]

    peak_ts = seg["stage_ft"].idxmax()
    peak_stage = float(seg["stage_ft"].max())
    net_rise = round(peak_stage - baseline_ft, 2)
    duration_hr = round((end_ts - start_ts).total_seconds() / 3600.0, 2)

    total_rain = round(float(rain_window["precip_in"].sum()), 2)
    peak_1hr_rain = round(float(rain_window["rain_1hr"].max()), 2)

    lag_min = None
    if peak_1hr_rain > 0:
        peak_rain_ts = rain_window["rain_1hr"].idxmax()
        lag_min = round((peak_ts - peak_rain_ts).total_seconds() / 60.0, 1)

    return {
        "start_ts": start_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "peak_ts": peak_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "end_ts": end_ts.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "duration_hr": duration_hr,
        "baseline_ft": round(baseline_ft, 2),
        "peak_stage_ft": round(peak_stage, 2),
        "net_rise_ft": net_rise,
        "total_rain_in": total_rain,
        "peak_1hr_rain_in": peak_1hr_rain,
        "lag_minutes": lag_min,
    }


def rebuild_storm_catalog(conn: sqlite3.Connection) -> int:
    """Recompute all storm events from full database history and store in storm_events."""
    gauge = db.read_gauge(conn)
    rain = db.read_rain(conn)
    storms = detect_storms(gauge, rain)

    conn.execute("DELETE FROM storm_events")
    if storms.empty:
        conn.commit()
        return 0

    cols = [
        "start_ts", "peak_ts", "end_ts", "duration_hr", "baseline_ft",
        "peak_stage_ft", "net_rise_ft", "total_rain_in", "peak_1hr_rain_in", "lag_minutes"
    ]
    rows = list(storms[cols].itertuples(index=False, name=None))
    conn.executemany(
        f"INSERT INTO storm_events ({', '.join(cols)}) VALUES ({', '.join(['?']*len(cols))})",
        rows,
    )
    conn.commit()
    return len(rows)


def read_storms(conn: sqlite3.Connection) -> pd.DataFrame:
    """Load cataloged storms ordered newest first."""
    df = pd.read_sql_query("SELECT * FROM storm_events ORDER BY peak_ts DESC", conn)
    for c in ("start_ts", "peak_ts", "end_ts"):
        if c in df.columns and not df.empty:
            df[c] = pd.to_datetime(df[c], utc=True)
    return df


def extended_records(conn: sqlite3.Connection) -> dict:
    """Compute fastest 1-hour rise and wettest storm in addition to db.records()."""
    base = db.records(conn)
    if not base:
        return {}

    gauge = db.read_gauge(conn)
    # 4 steps = 1 hour rise on 15-min data
    rise_1hr = gauge["stage_ft"].diff(4)
    if not rise_1hr.dropna().empty:
        max_rise_ts = rise_1hr.idxmax()
        base["fastest_rise_ft_hr"] = round(float(rise_1hr.loc[max_rise_ts]), 2)
        base["fastest_rise_ts"] = max_rise_ts

    wettest = conn.execute(
        "SELECT peak_ts, total_rain_in, peak_stage_ft FROM storm_events ORDER BY total_rain_in DESC LIMIT 1"
    ).fetchone()
    if wettest and wettest[1] is not None:
        base["wettest_rain_in"] = wettest[1]
        base["wettest_ts"] = pd.Timestamp(wettest[0])
        base["wettest_peak_ft"] = wettest[2]

    return base