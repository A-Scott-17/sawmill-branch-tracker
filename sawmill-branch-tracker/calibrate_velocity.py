"""Calibrate local Ashley Drive water speed (MANNING_K) from a bridge float test.

Usage:
    python calibrate_velocity.py --width 42 --seconds 14.5 --stage 4.10
    python calibrate_velocity.py --width 42 --seconds 14.5 --stage 4.10 --apply
"""
from __future__ import annotations

import argparse
import re
from pathlib import Path

from src import config, db, hydraulics

CONFIG_PATH = Path(__file__).resolve().parent / "src" / "config.py"


def _latest_stage_fallback() -> float | None:
    try:
        conn = db.connect()
        g = db.read_gauge(conn)
        conn.close()
        if not g.empty:
            return round(float(g["stage_ft"].iloc[-1]), 2)
    except Exception:
        pass
    return None


def _write_k_to_config(new_k: float) -> None:
    text = CONFIG_PATH.read_text(encoding="utf-8")
    text = re.sub(
        r'^(MANNING_K\s*=\s*).*$',
        rf'\g<1>float(os.environ.get("SAWMILL_MANNING_K", "{new_k}"))',
        text,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r'^(MANNING_CALIBRATED\s*=\s*).*$',
        r'\g<1>os.environ.get("SAWMILL_MANNING_CALIBRATED", "true").lower() == "true"',
        text,
        flags=re.MULTILINE,
    )
    CONFIG_PATH.write_text(text, encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--width", type=float, required=True, help="Ashley Drive bridge deck width in feet")
    ap.add_argument("--seconds", type=float, required=True, help="Seconds for floating stick/leaf to pass under bridge")
    ap.add_argument("--stage", type=float, default=None, help="USGS gage height (ft) during test (defaults to latest DB reading)")
    ap.add_argument("--apply", action="store_true", help="Save calibrated MANNING_K directly into src/config.py")
    args = ap.parse_args()

    stage_ft = args.stage if args.stage is not None else _latest_stage_fallback()
    if stage_ft is None:
        raise RuntimeError("Could not read latest stage from SQLite; pass --stage explicitly (e.g. --stage 3.25).")

    res = hydraulics.solve_k_from_float_test(args.width, args.seconds, stage_ft)
    print(f"Bridge Width     : {args.width:.1f} ft")
    print(f"Transit Time     : {args.seconds:.1f} sec")
    print(f"Gauge Stage      : {stage_ft:.2f} ft")
    print(f"Surface Velocity : {res['surface_fps']:.2f} ft/s")
    print(f"Mean Velocity    : {res['mean_fps']:.2f} ft/s ({res['mean_mph']:.2f} mph)")
    print(f"Calibrated K     : {res['new_manning_k']} (previous default: {config.MANNING_K})")

    if args.apply:
        _write_k_to_config(res["new_manning_k"])
        print("\nUpdated MANNING_K and MANNING_CALIBRATED=True in src/config.py.")
        print("Run `python publish.py --offline` to refresh web/site_data.json.")
    else:
        print("\nAdd `--apply` to save this calibrated K constant into src/config.py.")


if __name__ == "__main__":
    main()
