async function initDashboard() {
  let data;
  try {
    const res = await fetch("site_data.json?_=" + Date.now());
    if (!res.ok) throw new Error("HTTP " + res.status);
    data = await res.json();
  } catch (err) {
    document.getElementById("trail-headline").textContent = "Could not load site_data.json";
    document.getElementById("trail-detail").textContent =
      "Run `python publish.py` first and serve this folder via a local web server (e.g. `python -m http.server 8000 -d web`).";
    return;
  }

  // Header & Hero Verdict
  document.getElementById("last-updated").textContent = "Updated " + data.current.last_reading;
  const hero = document.getElementById("hero-banner");
  const chip = document.getElementById("trail-badge");
  hero.style.borderLeftColor = data.trail.color;
  chip.style.backgroundColor = data.trail.color;
  chip.textContent = data.trail.label.toUpperCase();

  document.getElementById("trail-headline").textContent =
    data.trail.clearance_to_overtop_ft > 0
      ? `${data.trail.clearance_to_overtop_ft.toFixed(2)} ft below low-trail overtopping`
      : `${Math.abs(data.trail.clearance_to_overtop_ft).toFixed(2)} ft OVER low-trail threshold`;
  document.getElementById("trail-detail").textContent = data.trail.detail;
  if (data.trail.mud_advisory) {
    document.getElementById("mud-alert").classList.remove("hidden");
  }

  document.getElementById("current-stage").textContent = data.current.stage_ft.toFixed(2) + " ft";
  const sign = data.current.delta_baseflow_ft >= 0 ? "+" : "";
  document.getElementById("baseflow-delta").textContent =
    `${sign}${data.current.delta_baseflow_ft.toFixed(2)} ft vs baseflow (${data.current.baseflow_ft.toFixed(2)} ft)`;
  document.getElementById("trail-clearance").textContent =
    Math.max(0, data.trail.clearance_to_overtop_ft).toFixed(2) + " ft";
  document.getElementById("rate-label").textContent =
    `Trend: ${data.current.rate_label} (${data.current.rate_ft_hr >= 0 ? "+" : ""}${data.current.rate_ft_hr.toFixed(2)} ft/hr)`;

  // Rolling Record Badges
  document.getElementById("percentile-note").textContent =
    `Higher than ${data.current.percentile_rank}% of readings since ${data.badges.all_time.since_date}`;

  const b7 = data.badges["7d"] || {};
  const b30 = data.badges["30d"] || {};
  const rollingItems = [
    { title: "7-Day High", val: b7.high ? b7.high.toFixed(2) + " ft" : "--", note: b7.high_ts || "" },
    { title: "7-Day Low", val: b7.low ? b7.low.toFixed(2) + " ft" : "--", note: b7.low_ts || "" },
    { title: "30-Day High", val: b30.high ? b30.high.toFixed(2) + " ft" : "--", note: b30.high_ts || "" },
    { title: "30-Day Low", val: b30.low ? b30.low.toFixed(2) + " ft" : "--", note: b30.low_ts || "" },
    { title: "7-Day Rainfall", val: data.badges.rain_7d_in.toFixed(2) + " in", note: `Last 24h: ${data.badges.rain_24h_in.toFixed(2)} in` },
    {
      title: "Dry Streak",
      val: data.badges.dry_streak_days !== null ? `${data.badges.dry_streak_days} days` : "--",
      note: "Since last >= 0.75 ft rise"
    },
  ];
  document.getElementById("rolling-badges").innerHTML = rollingItems
    .map(b => `<div class="stat-badge"><div class="b-title">${b.title}</div><div class="b-val">${b.val}</div><div class="b-note">${b.note}</div></div>`)
    .join("");

  // SVG Canal Cross-Section + What-If Rain Simulator
  const bedFt = data.trail.thresholds.bed_ft;
  const bankFt = data.trail.thresholds.bank_top_ft;
  const ftToY = (ft) => {
    const clamped = Math.max(bedFt, Math.min(bankFt + 0.5, ft));
    const ratio = (clamped - bedFt) / (bankFt + 0.5 - bedFt);
    return 235 - ratio * 165;
  };

  const liveY = ftToY(data.current.stage_ft);
  document.getElementById("live-water-rect").setAttribute("y", liveY);
  document.getElementById("live-water-rect").setAttribute("height", 235 - liveY);
  document.getElementById("live-water-line").setAttribute("y1", liveY);
  document.getElementById("live-water-line").setAttribute("y2", liveY);
  document.getElementById("svg-stage-text").textContent = data.current.stage_ft.toFixed(2) + " ft";
  document.getElementById("svg-stage-text").setAttribute("y", Math.max(40, liveY - 12));
  document.querySelector("#canal-svg rect[x='255']").setAttribute("y", Math.max(22, liveY - 30));

  const overtopY = ftToY(data.trail.thresholds.overtop_ft);
  document.getElementById("line-overtop").setAttribute("y1", overtopY);
  document.getElementById("line-overtop").setAttribute("y2", overtopY);
  document.getElementById("lbl-overtop").setAttribute("y", overtopY - 5);
  document.getElementById("lbl-overtop").textContent = `Low Trail Overtop (${data.trail.thresholds.overtop_ft.toFixed(1)} ft)`;

  const lowspotY = ftToY(data.trail.thresholds.low_spot_ft);
  document.getElementById("line-lowspot").setAttribute("y1", lowspotY);
  document.getElementById("line-lowspot").setAttribute("y2", lowspotY);
  document.getElementById("lbl-lowspot").setAttribute("y", lowspotY - 5);
  document.getElementById("lbl-lowspot").textContent = `Low-Spot Puddles (${data.trail.thresholds.low_spot_ft.toFixed(1)} ft)`;

  const updateSim = (rainIn) => {
    document.getElementById("sim-rain-val").textContent = rainIn.toFixed(2) + " in";
    const wetness = 1.0 + Math.min(0.4, data.forecast.api_7d_in * 0.15);
    const simStage = data.current.stage_ft + rainIn * 1.35 * wetness;
    const simY = ftToY(simStage);
    document.getElementById("sim-water-rect").setAttribute("y", simY);
    document.getElementById("sim-water-rect").setAttribute("height", 235 - simY);
    document.getElementById("sim-water-line").setAttribute("y1", simY);
    document.getElementById("sim-water-line").setAttribute("y2", simY);

    let msg = `Estimated crest: <strong>${simStage.toFixed(2)} ft</strong> — `;
    if (simStage >= data.trail.thresholds.overtop_ft) msg += "Low-lying trail sections would flood.";
    else if (simStage >= data.trail.thresholds.low_spot_ft) msg += "Expect low-spot puddles on trail.";
    else msg += "Remains safely within canal banks.";
    document.getElementById("sim-outcome").innerHTML = msg;
  };

  const slider = document.getElementById("rain-sim");
  slider.value = Math.min(5, data.forecast.qpf_24h_in);
  updateSim(parseFloat(slider.value));
  slider.addEventListener("input", (e) => updateSim(parseFloat(e.target.value)));
  document.getElementById("sim-reset").addEventListener("click", () => {
    slider.value = Math.min(5, data.forecast.qpf_24h_in);
    updateSim(parseFloat(slider.value));
  });

  // Forecast & Flood Score
  document.getElementById("qpf-source-tag").textContent = data.forecast.source + " QPF";
  document.getElementById("flood-score-num").textContent = data.forecast.flood_score;
  document.getElementById("flood-score-ring").style.borderColor = data.forecast.flood_color;
  document.getElementById("flood-tier-label").textContent = data.forecast.flood_tier;
  document.getElementById("flood-summary").textContent = data.forecast.saturation_detail;
  document.getElementById("qpf-24h").textContent = data.forecast.qpf_24h_in.toFixed(2) + " in";
  document.getElementById("pred-peak").textContent = data.forecast.predicted_peak_ft.toFixed(2) + " ft";
  document.getElementById("soil-api").textContent = data.forecast.api_7d_in.toFixed(2) + " in";
  document.getElementById("soil-state").textContent = data.forecast.saturation_label;

  // Local Ashley Drive Water Speed & Flow Card
  const hyd = data.hydraulics && data.hydraulics.current;
  if (hyd) {
    document.getElementById("hydraulics-badge").textContent =
      hyd.calibrated ? "Field-Calibrated K=" + hyd.manning_k : "Channel Rating Est.";
    document.getElementById("hydraulics-text").innerHTML =
      `Moving at <strong>${hyd.velocity_mph.toFixed(2)} mph</strong> (${hyd.velocity_fps.toFixed(2)} ft/s • ${hyd.flow_label}) ` +
      `with <strong>${Math.round(hyd.discharge_gps).toLocaleString()} gal/sec</strong> (${hyd.discharge_cfs.toFixed(0)} cfs) passing under Ashley Drive ` +
      `(vs ${data.hydraulics.baseflow.velocity_mph.toFixed(2)} mph at normal baseflow).`;
  }

  // 7-Day Hydrograph with Weekly Normal Band
  if (window.Plotly && data.series_7d.length) {
    const xs = data.series_7d.map(d => d.iso);
    const ys = data.series_7d.map(d => d.stage_ft);
    const rains = data.series_7d.map(d => d.rain_in);
    const band = data.current.normal_band;

    Plotly.newPlot("hydrograph-chart", [
      {
        x: xs,
        y: xs.map(() => band.p75),
        mode: "lines",
        line: { width: 0 },
        showlegend: false,
        hoverinfo: "skip"
      },
      {
        x: xs,
        y: xs.map(() => band.p25),
        mode: "lines",
        line: { width: 0 },
        fill: "tonexty",
        fillcolor: "rgba(67, 160, 71, 0.14)",
        name: `Typical Range (${band.p25}–${band.p75} ft)`
      },
      {
        x: xs,
        y: ys,
        mode: "lines",
        name: "Stage (ft)",
        line: { color: "#0277bd", width: 2.5 }
      },
      {
        x: xs,
        y: rains,
        type: "bar",
        name: "Hourly Rain (in)",
        yaxis: "y2",
        marker: { color: "rgba(0, 137, 123, 0.55)" }
      }
    ], {
      margin: { l: 45, r: 45, t: 15, b: 35 },
      hovermode: "x unified",
      legend: { orientation: "h", y: -0.2 },
      yaxis: { title: "Stage (ft)" },
      yaxis2: { title: "Rain (in)", overlaying: "y", side: "right", autorange: "reversed", showgrid: false }
    }, { responsive: true });
  }

  // All-Time Extremes
  const at = data.badges.all_time;
  document.getElementById("record-span").textContent =
    `${at.total_readings.toLocaleString()} readings since ${at.since_date}`;
  const allTimeItems = [
    { title: "All-Time Crest", val: at.max_ft.toFixed(2) + " ft", note: at.max_date },
    { title: "All-Time Low", val: at.min_ft.toFixed(2) + " ft", note: at.min_date },
    { title: "Fastest 1-Hr Rise", val: at.fastest_rise_ft_hr ? `+${at.fastest_rise_ft_hr} ft/hr` : "--", note: at.fastest_rise_date || "" },
    { title: "Wettest Storm", val: at.wettest_rain_in ? `${at.wettest_rain_in.toFixed(2)} in` : "--", note: at.wettest_date || "" },
  ];
  document.getElementById("alltime-badges").innerHTML = allTimeItems
    .map(b => `<div class="stat-badge"><div class="b-title">${b.title}</div><div class="b-val">${b.val}</div><div class="b-note">${b.note}</div></div>`)
    .join("");

  // Storm Comparison Selector
  const storms = data.storms || [];
  if (storms.length >= 2 && window.Plotly) {
    const selA = document.getElementById("storm-a");
    const selB = document.getElementById("storm-b");
    const opts = storms
      .map((s, i) => `<option value="${i}">${s.date_label} — Peak ${s.peak_stage_ft.toFixed(2)} ft (~${s.peak_speed_mph.toFixed(1)} mph) • ${s.total_rain_in.toFixed(2)} in rain</option>`)
      .join("");
    selA.innerHTML = opts;
    selB.innerHTML = opts;
    selB.selectedIndex = 1;

    const renderCompare = () => {
      const a = storms[selA.selectedIndex];
      const b = storms[selB.selectedIndex];
      Plotly.newPlot("storm-compare-chart", [
        {
          x: a.curve.map(p => p.hr),
          y: a.curve.map(p => p.ft),
          mode: "lines",
          name: `${a.date_label} (${a.peak_stage_ft.toFixed(2)} ft)`,
          line: { color: "#0277bd", width: 2.5 }
        },
        {
          x: b.curve.map(p => p.hr),
          y: b.curve.map(p => p.ft),
          mode: "lines",
          name: `${b.date_label} (${b.peak_stage_ft.toFixed(2)} ft)`,
          line: { color: "#ef6c00", width: 2.5 }
        }
      ], {
        margin: { l: 45, r: 20, t: 15, b: 40 },
        xaxis: { title: "Hours Relative to Storm Onset (Hour 0)" },
        yaxis: { title: "Stage (ft)" },
        legend: { orientation: "h", y: -0.25 }
      }, { responsive: true });
    };
    selA.addEventListener("change", renderCompare);
    selB.addEventListener("change", renderCompare);
    renderCompare();
  }
}

initDashboard();
setInterval(initDashboard, 15 * 60 * 1000); 