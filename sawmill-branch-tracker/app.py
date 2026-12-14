"""Sawmill Branch Tracker - Streamlit dashboard (Phases 2 & 3).

Run:  streamlit run app.py
"""
import os

import pandas as pd
import streamlit as st

from src import config, db, metrics, storm_engine, sync, visuals

st.set_page_config(page_title="Sawmill Branch Tracker", page_icon="🌊", layout="wide")

st.markdown("""
<style>
.badge{border-radius:10px;padding:14px 16px;color:#fff;line-height:1.25}
.badge .t{font-size:0.8rem;opacity:.9}
.badge .l{font-size:1.35rem;font-weight:700}
.badge .d{font-size:0.8rem;opacity:.95;margin-top:2px}
</style>""", unsafe_allow_html=True)


@st.cache_data(ttl=config.CACHE_TTL_S, show_spinner="Syncing with USGS...")
def run_sync() -> dict:
    if os.environ.get("SAWMILL_NO_SYNC"):
        return {"skipped": True}
    try:
        return sync.sync()
    except Exception as e:  # keep the app usable on cached data
        return {"error": str(e)}


@st.cache_data(ttl=config.CACHE_TTL_S)
def load_data(sync_key: str):
    conn = db.connect()
    try:
        storms = storm_engine.read_storms(conn)
        if storms.empty:
            storm_engine.rebuild_storm_catalog(conn)
            storms = storm_engine.read_storms(conn)
        since = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=30)
        return (
            db.read_gauge(conn, since),
            db.read_rain(conn, since),
            storm_engine.extended_records(conn),
            storms,
        )
    finally:
        conn.close()


# ---------------- sidebar ----------------
st.sidebar.title("Sawmill Branch")
window_days = st.sidebar.select_slider("Chart window (days)", options=[1, 3, 7, 14, 30], value=7)
if st.sidebar.button("Refresh now"):
    st.cache_data.clear()
    st.rerun()

# ---------------- data ----------------
result = run_sync()
gauge, rain, recs, storms = load_data(repr(result))

st.title("Sawmill Branch at Ashley Drive")
if "error" in result:
    st.warning(f"Live sync failed, showing stored data. ({result['error'][:200]})")
if gauge.empty:
    st.error("No recent readings in the database. Run `python backfill.py` first.")
    st.stop()

stage = float(gauge["stage_ft"].iloc[-1])
baseflow, baseflow_src = metrics.baseflow_estimate(gauge)
rate = metrics.rate_of_change(gauge)
status = metrics.trail_status(stage)
age = metrics.data_age(gauge)
last_local = gauge.index[-1].tz_convert(config.LOCAL_TZ)

# ---------------- KPI strip ----------------
c1, c2, c3, c4 = st.columns([1, 1, 1.4, 1])
c1.metric("Current stage", f"{stage:.2f} ft", f"{stage - baseflow:+.2f} ft vs baseflow",
          delta_color="inverse", help=f"Baseflow ~{baseflow:.2f} ft ({baseflow_src}).")
c2.metric("Rate of change", "n/a" if rate is None else f"{rate:+.2f} ft/hr", metrics.classify_rate(rate),
          delta_color="off", help="Linear slope over the last 4 readings (~45 min).")
c3.markdown(f'<div class="badge" style="background:{status.color}"><div class="t">TRAIL CONDITION</div>'
            f'<div class="l">{status.label}</div><div class="d">{status.detail}</div></div>',
            unsafe_allow_html=True)
c4.metric("Last reading", last_local.strftime("%I:%M %p"), f"{int(age.total_seconds() // 60)} min ago",
          delta_color="off")

if age > pd.Timedelta(minutes=config.STALE_AFTER_MIN):
    st.warning(f"Newest reading is {age.total_seconds() / 3600:.1f} hours old. The gauge may be offline.")
if gauge["provisional"].iloc[-1]:
    st.caption("Latest values are provisional USGS data and may be revised.")

# ---------------- charts ----------------
left, right = st.columns([1, 1.5])
with left:
    st.subheader("Canal cross-section")
    record_high = recs.get("max_ft")
    st.plotly_chart(visuals.canal_cross_section(stage, baseflow, record_high_ft=record_high),
                    width="stretch")
    st.caption("Channel shape and trail thresholds are placeholders until calibrated (Phase 5).")
with right:
    st.subheader(f"Stage & rainfall, last {window_days} days")
    cutoff = gauge.index[-1] - pd.Timedelta(days=window_days)
    g_win, r_win = gauge[gauge.index >= cutoff], rain[rain.index >= cutoff]
    st.plotly_chart(visuals.hydrograph(g_win, r_win), width="stretch")
    if rain.empty:
        st.info("No rainfall data stored yet (rain station returned nothing). Phase 4 adds an Open-Meteo fallback.")

# ---------------- Phase 3: Storm Catalog & Records ----------------
st.divider()
st.subheader("All-Time Extremes & Storm Catalog")

if recs:
    tz = config.LOCAL_TZ
    r1, r2, r3, r4 = st.columns(4)
    r1.metric("All-time high", f"{recs['max_ft']:.2f} ft", recs["max_ts"].tz_convert(tz).strftime("%b %d, %Y"), delta_color="off")
    r2.metric("All-time low", f"{recs['min_ft']:.2f} ft", recs["min_ts"].tz_convert(tz).strftime("%b %d, %Y"), delta_color="off")
    if "fastest_rise_ft_hr" in recs:
        r3.metric("Fastest 1-hr rise", f"+{recs['fastest_rise_ft_hr']:.2f} ft/hr", recs["fastest_rise_ts"].tz_convert(tz).strftime("%b %d, %Y"), delta_color="off")
    if "wettest_rain_in" in recs:
        r4.metric("Wettest storm", f"{recs['wettest_rain_in']:.2f} in", recs["wettest_ts"].tz_convert(tz).strftime("%b %d, %Y"), delta_color="off")

if not storms.empty:
    tz = config.LOCAL_TZ
    display_df = pd.DataFrame({
        "Peak Date": storms["peak_ts"].dt.tz_convert(tz).dt.strftime("%Y-%m-%d %I:%M %p"),
        "Peak Stage (ft)": storms["peak_stage_ft"],
        "Net Rise (ft)": storms["net_rise_ft"],
        "Duration (hr)": storms["duration_hr"],
        "Total Rain (in)": storms["total_rain_in"],
        "Peak 1-Hr Rain (in)": storms["peak_1hr_rain_in"],
        "Lag (min)": storms["lag_minutes"],
    })
    st.dataframe(display_df, width="stretch", hide_index=True)

    if len(storms) >= 2:
        st.subheader("Storm Hydrograph Comparison (Aligned at Hour 0)")
        labels = [
            f"{row['peak_ts'].tz_convert(tz):%b %d, %Y} — Peak {row['peak_stage_ft']:.2f} ft ({row['total_rain_in']:.2f} in rain)"
            for _, row in storms.iterrows()
        ]
        col_a, col_b = st.columns(2)
        idx_a = col_a.selectbox("Storm A", range(len(labels)), index=0, format_func=lambda i: labels[i])
        idx_b = col_b.selectbox("Storm B", range(len(labels)), index=1, format_func=lambda i: labels[i])

        conn = db.connect()
        try:
            st.plotly_chart(visuals.storm_comparison(conn, storms.iloc[idx_a], storms.iloc[idx_b]), width="stretch")
        finally:
            conn.close()