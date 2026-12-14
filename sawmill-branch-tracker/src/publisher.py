"""Build a standalone JSON data bundle (web/site_data.json) for the public HTML frontend."""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from . import config, db, hydraulics, metrics, predictor, storm_engine, sync, weather_client


def _window_stats(df: pd.DataFrame, col: str, days: int, now: pd.Timestamp, tz: str) -> dict:
    sub = df[df.index >= (now - pd.Timedelta(days=days))]
    if sub.empty:
        return {}
    hi_ts = sub[col].idxmax()
    lo_ts = sub[col].idxmin()
    hi_val = float(sub.loc[hi_ts, col])
    low_val = float(sub.loc[lo_ts, col])
    hi_flow = hydraulics.estimate_flow(hi_val)
    lo_flow = hydraulics.estimate_flow(low_val)
    return {
        "high": round(float(sub.loc[hi_ts, col]), 2),
        "high_ts": hi_ts.tz_convert(tz).strftime("%b %d, %I:%M %p"),
        "high_speed_mph": hi_flow["velocity_mph"],
        "high_speed_fps": hi_flow["velocity_fps"],
        "low": round(float(sub.loc[lo_ts, col]), 2),
        "low_ts": lo_ts.tz_convert(tz).strftime("%b %d, %I:%M %p"),
        "low_speed_mph": lo_flow["velocity_mph"],
        "high_speed_fps": hi_flow["velocity_fps"],
    }


def _weekly_normal_band(full_gauge: pd.DataFrame, now: pd.Timestamp) -> dict:
    """Compute historical 25th-75th percentile stage for the current week of year."""
    if full_gauge.empty:
        return {"p25": 2.9, "median": 3.05, "p75": 3.25}
    week_num = now.isocalendar().week
    weeks = full_gauge.index.isocalendar().week
    same_week = full_gauge[(weeks >= week_num - 1) & (weeks <= week_num + 1)]["stage_ft"]
    if len(same_week) < 50:
        same_week = full_gauge["stage_ft"]
    return {
        "p25": round(float(same_week.quantile(0.25)), 2),
        "median": round(float(same_week.quantile(0.50)), 2),
        "p75": round(float(same_week.quantile(0.75)), 2),
    }


def build_site_data(run_live_sync: bool = True, output_path: Path = config.WEB_DATA_PATH) -> dict:
    """Sync latest readings, compute badges/forecasts/hydraulics, and write JSON for the frontend."""
    conn = db.connect()
    try:
        if run_live_sync:
            try:
                sync.sync(conn)
            except Exception:
                pass

        storms = storm_engine.read_storms(conn)
        if storms.empty:
            storm_engine.rebuild_storm_catalog(conn)
            storms = storm_engine.read_storms(conn)

        full_gauge = db.read_gauge(conn)
        if full_gauge.empty:
            raise RuntimeError("No gauge readings found in SQLite. Run backfill.py first.")

        now = full_gauge.index[-1]
        tz = config.LOCAL_TZ
        gauge_30d = full_gauge[full_gauge.index >= (now - pd.Timedelta(days=30))]
        rain_30d = db.read_rain(conn, since=(now - pd.Timedelta(days=30)))

        current_stage = round(float(full_gauge["stage_ft"].iloc[-1]), 2)
        baseflow, baseflow_src = metrics.baseflow_estimate(gauge_30d)
        rate = metrics.rate_of_change(gauge_30d)
        status = metrics.trail_status(current_stage)
        recs = storm_engine.extended_records(conn)

        # Local Ashley Drive hydraulic rating curve (velocity & discharge)
        flow_now = hydraulics.estimate_flow(current_stage)
        flow_base = hydraulics.estimate_flow(baseflow)
        flow_alltime_peak = hydraulics.estimate_flow(float(recs["max_ft"]))

        # Historical percentile rank of current water level
        pct_rank = int(round((full_gauge["stage_ft"] <= current_stage).mean() * 100))

        # Dry-streak calculation (days since last >= 0.75 ft rise)
        if not storms.empty:
            last_storm_end = storms["end_ts"].iloc[0]
            dry_days = max(0, int((now - last_storm_end).total_seconds() // 86400))
            hours_since_receded = round((now - last_storm_end).total_seconds() / 3600.0, 1)
        else:
            dry_days = None
            hours_since_receded = None

        # Trail usability & post-storm mud advisory
        clearance_ft = round(config.TRAIL_OVERTOP_FT - current_stage, 2)
        puddle_margin_ft = round(config.TRAIL_LOW_SPOT_FT - current_stage, 2)
        mud_advisory = (
            hours_since_receded is not None
            and hours_since_receded <= 18.0
            and current_stage < config.TRAIL_LOW_SPOT_FT
        )

        # Phase 4 weather & runoff prediction
        qpf_df, qpf_source = weather_client.get_forecast_qpf(hours_ahead=48)
        qpf_24h = round(float(qpf_df.head(24)["qpf_in"].sum()), 2) if not qpf_df.empty else 0.0
        qpf_48h = round(float(qpf_df["qpf_in"].sum()), 2) if not qpf_df.empty else 0.0
        api_in = predictor.compute_api(rain_30d)
        sat_label, sat_detail = predictor.classify_saturation(api_in)
        pred_peak, pred_method = predictor.predict_peak_stage(current_stage, api_in, qpf_24h, storms)
        flood_risk = predictor.flood_potential_score(current_stage, pred_peak, api_in, qpf_24h)

        # Rolling rainfall totals
        rain_24h = round(float(rain_30d[rain_30d.index >= (now - pd.Timedelta(hours=24))]["precip_in"].sum()), 2) if not rain_30d.empty else 0.0
        rain_7d = round(float(rain_30d[rain_30d.index >= (now - pd.Timedelta(days=7))]["precip_in"].sum()), 2) if not rain_30d.empty else 0.0

        # 7-day hourly series for the web hydrograph
        g_7d = gauge_30d[gauge_30d.index >= (now - pd.Timedelta(days=7))]["stage_ft"].resample("1h").mean().dropna()
        r_7d = rain_30d[rain_30d.index >= (now - pd.Timedelta(days=7))]["precip_in"].resample("1h").sum() if not rain_30d.empty else pd.Series(dtype=float)

        series_7d = []
        for ts, stg in g_7d.items():
            series_7d.append({
                "ts": ts.tz_convert(tz).strftime("%b %d %I:%M %p"),
                "iso": ts.isoformat(),
                "stage_ft": round(float(stg), 2),
                "rain_in": round(float(r_7d.get(ts, 0.0)), 2),
            })

        # Format top 12 storms for the frontend catalog + comparison selector
        storm_list = []
        for idx, row in storms.head(12).iterrows():
            s_start = row["start_ts"] - pd.Timedelta(hours=2)
            s_end = row["end_ts"] + pd.Timedelta(hours=4)
            seg = full_gauge[(full_gauge.index >= s_start) & (full_gauge.index <= s_end)]["stage_ft"].resample("30min").mean().dropna()
            curve = [
                {"hr": round((t - row["start_ts"]).total_seconds() / 3600.0, 2), "ft": round(float(v), 2)}
                for t, v in seg.items()
            ]
            st_flow = hydraulics.estimate_flow(float(row["peak_stage_ft"]))
            storm_list.append({
                "id": int(row["event_id"]),
                "date_label": row["peak_ts"].tz_convert(tz).strftime("%b %d, %Y"),
                "peak_time": row["peak_ts"].tz_convert(tz).strftime("%b %d, %Y %I:%M %p"),
                "peak_stage_ft": float(row["peak_stage_ft"]),
                "peak_speed_mph": st_flow["velocity_mph"],
                "net_rise_ft": float(row["net_rise_ft"]),
                "duration_hr": float(row["duration_hr"]),
                "total_rain_in": float(row["total_rain_in"]),
                "peak_1hr_rain_in": float(row["peak_1hr_rain_in"]),
                "lag_minutes": float(row["lag_minutes"]) if pd.notna(row["lag_minutes"]) else None,
                "curve": curve,
            })

        payload = {
            "generated_at": pd.Timestamp.now(tz=tz).strftime("%b %d, %Y %I:%M %p %Z"),
            "station": {
                "id": config.STAGE_SITE,
                "name": "Sawmill Branch at Ashley Drive",
                "location": "Summerville, SC",
                "rain_station_id": config.RAIN_SITE,
            },
            "current": {
                "stage_ft": current_stage,
                "last_reading": now.tz_convert(tz).strftime("%b %d, %I:%M %p"),
                "baseflow_ft": round(baseflow, 2),
                "baseflow_source": baseflow_src,
                "delta_baseflow_ft": round(current_stage - baseflow, 2),
                "rate_ft_hr": round(rate, 2) if rate is not None else 0.0,
                "rate_label": metrics.classify_rate(rate),
                "percentile_rank": pct_rank,
                "normal_band": _weekly_normal_band(full_gauge, now),
            },
            "hydraulics": {
                "current": flow_now,
                "baseflow": flow_base,
                "alltime_peak": flow_alltime_peak,
            },
            "trail": {
                "label": status.label,
                "color": status.color,
                "detail": status.detail,
                "clearance_to_overtop_ft": clearance_ft,
                "margin_to_puddles_ft": puddle_margin_ft,
                "mud_advisory": mud_advisory,
                "thresholds": {
                    "bed_ft": config.CHANNEL_BED_FT,
                    "low_spot_ft": config.TRAIL_LOW_SPOT_FT,
                    "overtop_ft": config.TRAIL_OVERTOP_FT,
                    "bank_top_ft": config.BANK_TOP_FT,
                },
            },
            "badges": {
                "7d": _window_stats(gauge_30d, "stage_ft", 7, now, tz),
                "30d": _window_stats(gauge_30d, "stage_ft", 30, now, tz),
                "rain_24h_in": rain_24h,
                "rain_7d_in": rain_7d,
                "dry_streak_days": dry_days,
                "all_time": {
                    "max_ft": round(float(recs["max_ft"]), 2),
                    "max_date": recs["max_ts"].tz_convert(tz).strftime("%b %d, %Y"),
                    "min_ft": round(float(recs["min_ft"]), 2),
                    "min_date": recs["min_ts"].tz_convert(tz).strftime("%b %d, %Y"),
                    "fastest_rise_ft_hr": recs.get("fastest_rise_ft_hr"),
                    "fastest_rise_date": recs["fastest_rise_ts"].tz_convert(tz).strftime("%b %d, %Y") if "fastest_rise_ts" in recs else None,
                    "wettest_rain_in": recs.get("wettest_rain_in"),
                    "wettest_date": recs["wettest_ts"].tz_convert(tz).strftime("%b %d, %Y") if "wettest_ts" in recs else None,
                    "total_readings": int(recs["n_rows"]),
                    "since_date": recs["first_ts"].tz_convert(tz).strftime("%b %d, %Y"),
                },
            },
            "forecast": {
                "source": qpf_source,
                "qpf_24h_in": qpf_24h,
                "qpf_48h_in": qpf_48h,
                "api_7d_in": api_in,
                "saturation_label": sat_label,
                "saturation_detail": sat_detail,
                "predicted_peak_ft": pred_peak,
                "prediction_method": pred_method,
                "flood_score": flood_risk["score"],
                "flood_tier": flood_risk["tier"],
                "flood_color": flood_risk["color"],
                "hourly_qpf": [
                    {"ts": t.tz_convert(tz).strftime("%a %I %p"), "in": round(float(v), 2)}
                    for t, v in qpf_df.head(24)["qpf_in"].items()
                ] if not qpf_df.empty else [],
            },
            "series_7d": series_7d,
            "storms": storm_list,
        }

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return payload
    finally:
        conn.close()


if __name__ == "__main__":
    data = build_site_data(run_live_sync=True)
    print(f"Published {config.WEB_DATA_PATH} (stage={data['current']['stage_ft']} ft, speed={data['hydraulics']['current']['velocity_mph']} mph)")
