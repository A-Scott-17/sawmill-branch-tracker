"""Refresh USGS + NWS data and export web/site_data.json for the HTML frontend.

Usage:
    python publish.py            # live sync + rebuild site_data.json
    python publish.py --offline  # build site_data.json from cached SQLite only
"""
import argparse
from src.publisher import build_site_data


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--offline", action="store_true", help="Skip network calls and use cached SQLite")
    args = ap.parse_args()
    data = build_site_data(run_live_sync=not args.offline)
    print(f"Updated web/site_data.json | Stage: {data['current']['stage_ft']:.2f} ft | Trail: {data['trail']['label']}")


if __name__ == "__main__":
    main()
