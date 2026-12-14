"""Plotly figures: canal cross-section ("tank") and dual-axis hydrograph """
from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from . import config, db, metrics

WATER = "rgba(30,136,229,0.65)"
EARTH = "rgba(141,110,99,0.85)"


def _ground_profile(x: np.ndarray) -> np.ndarray:
    half_bottom = config.CHANNEL_BOTTOM_WIDTH_FT / 2
    bed, bank, slope = config.CHANNEL_BED_FT, config.BANK_TOP_FT, config.CHANNEL_SIDE_SLOPE
    ax = np.abs(x)
    return np.where(ax <= half_bottom, bed, np.minimum(bed + (ax - half_bottom) / slope, bank))


def canal_cross_section(stage_ft: float, baseflow_ft: float,
                        record_high_ft: float | None = None,
                        forecast_peak_ft: float | None = None) -> go.Figure:
    bed, bank = config.CHANNEL_BED_FT, config.BANK_TOP_FT
    reach = config.CHANNEL_BOTTOM_WIDTH_FT / 2 + config.CHANNEL_SIDE_SLOPE * (bank - bed)
    x = np.linspace(-reach * 1.6, reach * 1.6, 801)
    ground = _ground_profile(x)
    water_top = np.maximum(ground, stage_ft)
    floor = np.full_like(x, bed - 1.5)

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=x, y=floor, mode="lines", line=dict(width=0), hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(x=x, y=ground, mode="lines", line=dict(color="#5d4037", width=2),
                             fill="tonexty", fillcolor=EARTH, hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(x=x, y=ground, mode="lines", line=dict(width=0), hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(x=x, y=water_top, mode="lines", line=dict(color="#1565c0", width=2),
                             fill="tonexty", fillcolor=WATER, hoverinfo="skip", showlegend=False))

    lines = [
        (baseflow_ft, "Baseflow", "#1e88e5", "dot"),
        (config.TRAIL_OVERTOP_FT, "Trail overtopping (uncalibrated)", "#c62828", "dash"),
    ]
    if record_high_ft is not None:
        lines.append((record_high_ft, "All-time record high", "#6a1b9a", "dashdot"))
    if forecast_peak_ft is not None:
        lines.append((forecast_peak_ft, "24-hr forecast peak", "#ef6c00", "dash"))

    for y, label, color, dash in lines:
        fig.add_hline(y=y, line=dict(color=color, width=1.5, dash=dash),
                      annotation_text=f"{label}: {y:.2f} ft", annotation_position="top right",
                      annotation_font=dict(size=11, color=color))

    fig.add_annotation(x=0, y=stage_ft, text=f"<b>{stage_ft:.2f} ft</b>", showarrow=False,
                       yshift=14, font=dict(size=15, color="#0d47a1"))

    top = max([bank + 1.5, stage_ft + 1.0] + ([record_high_ft + 0.6] if record_high_ft else [])
              + ([forecast_peak_ft + 0.6] if forecast_peak_ft else []))
    fig.update_layout(
        height=430, margin=dict(l=10, r=10, t=10, b=10),
        xaxis=dict(title="Distance across canal (ft)", showgrid=False, zeroline=False),
        yaxis=dict(title="Gage height (ft)", range=[bed - 1.5, top], gridcolor="rgba(128,128,128,0.2)"),
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def hydrograph(gauge: pd.DataFrame, rain: pd.DataFrame, tz: str = config.LOCAL_TZ) -> go.Figure:
    g = gauge.tz_convert(tz)
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Scatter(
        x=g.index, y=g["stage_ft"], name="Stage (ft)", mode="lines",
        line=dict(color="#1565c0", width=2), fill="tozeroy", fillcolor="rgba(30,136,229,0.18)",
        hovertemplate="%{x|%b %d %I:%M %p}<br>%{y:.2f} ft<extra></extra>"), secondary_y=False)

    lo, hi = float(g["stage_ft"].min()), float(g["stage_ft"].max())
    lo_r = max(0.0, lo - 0.3)
    spread = max(hi - lo_r, 0.5)
    hi_r = lo_r + spread / 0.62          # leave the top ~third for rain bars
    for y, label, color in [(config.TRAIL_OVERTOP_FT, "Trail overtopping", "#c62828"),
                            (config.TRAIL_LOW_SPOT_FT, "Low-spot puddles", "#ef8f00")]:
        if lo_r < y < hi_r:
            fig.add_hline(y=y, line=dict(color=color, width=1, dash="dash"), secondary_y=False,
                          annotation_text=label, annotation_position="bottom right")

    hourly = metrics.hourly_rain_rate(rain)
    rain_max = 0.1
    if not hourly.empty:
        hourly = hourly.tz_convert(tz)
        hourly = hourly[hourly.index >= g.index[0].floor("h")]
        rain_max = max(0.1, float(hourly.max()))
        fig.add_trace(go.Bar(
            x=hourly.index + pd.Timedelta(minutes=30), y=hourly.values, name="Rain (in/hr)",
            marker_color="rgba(0,121,107,0.75)", width=3600 * 1000 * 0.85,
            hovertemplate="%{x|%b %d %I:%M %p}<br>%{y:.2f} in/hr<extra></extra>"), secondary_y=True)

    fig.update_yaxes(title_text="Stage (ft)", range=[lo_r, hi_r], secondary_y=False,
                     gridcolor="rgba(128,128,128,0.2)")
    fig.update_yaxes(title_text="Rain (in/hr)", range=[rain_max * 3.0, 0], secondary_y=True, showgrid=False)
    fig.update_layout(height=470, margin=dict(l=10, r=10, t=10, b=10), hovermode="x unified",
                      legend=dict(orientation="h", y=-0.12), plot_bgcolor="rgba(0,0,0,0)",
                      paper_bgcolor="rgba(0,0,0,0)")
    return fig 

def storm_comparison(
    conn,
    storm_a: pd.Series,
    storm_b: pd.Series,
    tz: str = config.LOCAL_TZ,
) -> go.Figure:
    """Overlay two storm hydrographs aligned at Hour 0 (start of storm rise)."""
    fig = go.Figure()
    colors = ["#1565c0", "#ef6c00"]

    for idx, (storm, color) in enumerate([(storm_a, colors[0]), (storm_b, colors[1])]):
        if storm is None:
            continue
        start = storm["start_ts"] - pd.Timedelta(hours=2)
        end = storm["end_ts"] + pd.Timedelta(hours=4)
        seg = db.read_gauge(conn, since=start)
        seg = seg[seg.index <= end]
        if seg.empty:
            continue

        rel_hours = (seg.index - storm["start_ts"]).total_seconds() / 3600.0
        label = (
            f"{storm['peak_ts'].tz_convert(tz):%b %d, %Y} "
            f"(Peak {storm['peak_stage_ft']:.2f} ft | Rain {storm['total_rain_in']:.2f} in)"
        )
        fig.add_trace(go.Scatter(
            x=rel_hours,
            y=seg["stage_ft"],
            mode="lines",
            name=label,
            line=dict(color=color, width=2.5),
            hovertemplate="Hour %{x:+.1f}<br>Stage: %{y:.2f} ft<extra></extra>",
        ))

    fig.add_vline(x=0, line=dict(color="gray", width=1, dash="dot"), annotation_text="Storm Onset (Hr 0)")
    fig.update_layout(
        height=380,
        margin=dict(l=10, r=10, t=20, b=10),
        xaxis=dict(title="Hours relative to storm onset", gridcolor="rgba(128,128,128,0.2)"),
        yaxis=dict(title="Gage height (ft)", gridcolor="rgba(128,128,128,0.2)"),
        legend=dict(orientation="h", y=-0.2),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified",
    )
    return fig