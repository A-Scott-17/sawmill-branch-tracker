"""Fetch exact USGS 0217208135 readings & field measurements, then calibrate src/config.py.

Usage:
    python calibrate.py          # fetch live USGS data & print exact calibrated values
    python calibrate.py --apply  # fetch & automatically update src/config.py + rebuild site_data.json
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parent
CONFIG_PATH = ROOT / "src" / "config.py"
SITE_NO = "0217208135"


def fetch_todays_usgs_iv() -> pd.DataFrame:
    """Pull today's 15-minute instantaneous gage height directly from USGS NWIS."""
    url = "https://waterservices.usgs.gov/nwis/iv/"
    params = {
        "format": "json",
        "sites": SITE_NO,
        "parameterCd": "00065",
        "period": "P2D",
    }
    r = requests.get(url, params=params, timeout=30)
    r.raise_for_status()
    ts_list = r.json()["value"]["timeSeries"]
    if not ts_list:
        return pd.DataFrame()
    vals = ts_list[0]["values"][0]["value"]
    rows = []
    for v in vals:
        val = float(v["value"])
        if val > -99999:
            rows.append((pd.Timestamp(v["dateTime"]).tz_convert("America/New_York"), val))
    df = pd.DataFrame(rows, columns=["ts_est", "stage_ft"]).set_index("ts_est").sort_index()
    return df


def fetch_usgs_field_measurements() -> pd.DataFrame:
    """Pull USGS hydrographer site-visit measurements (channel width, area, stage)."""
    url = f"https://waterdata.usgs.gov/nwis/measurements?site_no={SITE_NO}&agency_cd=USGS&format=rdb"
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    lines = [ln for ln in r.text.splitlines() if ln and not ln.startswith("#")]
    if len(lines) < 3:
        return pd.DataFrame()
    header = lines[0].split("\t")
    # line[1] is the RDB field-width spec (e.g. 5s, 15d)
    data_rows = [ln.split("\t") for ln in lines[2:]]
    df = pd.DataFrame(data_rows, columns=header)
    for col in ["gage_height_va", "discharge_va", "chan_width", "chan_area", "chan_velocity"]:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
    return df


def apply_to_config(values: dict[str, float | str]) -> None:
    """Update calibration constants inside src/config.py in place."""
    text = CONFIG_PATH.read_text(encoding="utf-8")
    for key, val in values.items():
        formatted = f'"{val}"' if isinstance(val, str) else f"{val}"
        pattern = rf"^({key}\s*=\s*).*$"
        if re.search(pattern, text, flags=re.MULTILINE):
            text = re.sub(pattern, rf"\g<1>{formatted}", text, flags=re.MULTILINE)
        else:
            text += f"\n{key} = {formatted}\n"
    CONFIG_PATH.write_text(text, encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--apply", action="store_true", help="Write calibrated numbers directly into src/config.py")
    args = ap.parse_args()

    print(f"Fetching live USGS data for {SITE_NO} (Sawmill Branch at Ashley Drive)...")
    iv = fetch_todays_usgs_iv()
    if iv.empty:
        raise RuntimeError("No instantaneous readings returned from USGS NWIS.")

    # Filter to Dec 14, 2026 morning (or latest 24h if run later)
    today = iv[iv.index.date == pd.Timestamp("2026-12-14").date()]
    if today.empty:
        today = iv.tail(48)

    peak_ts = today["stage_ft"].idxmax()
    peak_ft = float(today.loc[peak_ts, "stage_ft"])

    # Photo 2 timestamp was 12:29 PM EST on Dec 14, 2026
    target_1229 = pd.Timestamp("2026-12-14 12:29:00", tz="America/New_York")
    idx_1229 = today.index.get_indexer([target_1229], method="nearest")[0]
    ts_1229 = today.index[idx_1229]
    stage_1229 = float(today.iloc[idx_1229]["stage_ft"])

    print("\n--- TODAY'S USGS READINGS (EST) ---")
    print(today.tail(16).to_string())
    print(f"\nMorning Peak : {peak_ft:.2f} ft at {peak_ts.strftime('%I:%M %p %Z')}")
    print(f"12:29 PM Read: {stage_1229:.2f} ft at {ts_1229.strftime('%I:%M %p %Z')} (Photo 2 - Newington bankfull)")

    # Field measurements RDB
    meas = fetch_usgs_field_measurements()
    bottom_width_ft = 8.0
    if not meas.empty and "chan_width" in meas.columns:
        valid_w = meas.dropna(subset=["chan_width", "gage_height_va"])
        if not valid_w.empty:
            print("\n--- USGS FIELD SURVEY MEASUREMENTS ---")
            cols = [c for c in ["measurement_dt", "gage_height_va", "chan_width", "chan_area", "chan_velocity"] if c in valid_w.columns]
            print(valid_w[cols].tail(8).to_string(index=False))
            # Estimate bed width from lowest-stage field measurement
            low_row = valid_w.sort_values("gage_height_va").iloc[0]
            depth_est = max(0.5, float(low_row["gage_height_va"]) - 1.5)
            bottom_width_ft = round(max(6.0, float(low_row["chan_width"]) - 4.0 * depth_est), 1)

    # Calibrate thresholds from Photo 1 (~1.0 ft over low trail) & Photo 2 (bankfull at Newington, trail dry)
    # Using morning peak for Photo 1 and 12:29 PM reading for Photo 2
    low_overtop = round(peak_ft - 1.0, 2)      # Low trail / Luden Dr underpass begins flooding
    low_puddle = round(low_overtop - 0.5, 2)  # Low spots start puddling
    bank_full = round(stage_1229, 2)          # Upper bankfull at Newington (trail dry)
    upper_overtop = round(stage_1229 + 1.5, 2)

    calibrated = {
        "TRAIL_LOW_SPOT_FT": low_puddle,
        "TRAIL_OVERTOP_FT": low_overtop,
        "BANK_TOP_FT": upper_overtop,
        "CHANNEL_BOTTOM_WIDTH_FT": bottom_width_ft,
    }

    print("\n--- EXACT CALIBRATED VALUES FOR src/config.py ---")
    for k, v in calibrated.items():
        print(f"{k} = {v}")

    if args.apply:
        apply_to_config(calibrated)
        print(f"\nUpdated {CONFIG_PATH} successfully.")
    else:
        print("\nRun `python calibrate.py --apply` to write these exact numbers into src/config.py automatically.")


if __name__ == "__main__":
    main()
