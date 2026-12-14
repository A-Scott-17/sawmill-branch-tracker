"""One-time historical loader: USGS 15-minute data in chunks -> SQLite.

Usage:
    python backfill.py                       # May 2023 -> now
    python backfill.py --start 2024-01-26    # custom start
    python backfill.py --skip-rain           # stage only
Safe to re-run: rows are upserted by timestamp.
"""

import argparse
import logging
import time

import pandas as pd

from src import config, db, usgs_client


def main() -> None:
  ap = argparse.ArgumentParser(
      description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
  )
  ap.add_argument("--start", default=config.DEFAULT_BACKFILL_START)
  ap.add_argument("--end", default=None, help="default: now")
  ap.add_argument("--skip-rain", action="store_true")
  args = ap.parse_args()
  logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

  start = pd.Timestamp(args.start, tz="UTC")
  end = (
      pd.Timestamp(args.end, tz="UTC") if args.end else pd.Timestamp.now(tz="UTC")
  )
  conn, session = db.connect(), usgs_client.make_session()

  total_stage = total_rain = 0
  failed_chunks = []

  for a, b in usgs_client.date_chunks(start, end):
    msg = f"{a:%Y-%m-%d} -> {b:%Y-%m-%d}"
    try:
      n = db.upsert_gauge(conn, usgs_client.fetch_stage(a, b, session))
      total_stage += n
      msg += f"  stage rows: {n:>6}"
    except usgs_client.UsgsError as e:
      msg += "  stage rows: FAILED"
      failed_chunks.append((a, b, "stage", str(e)))

    time.sleep(0.5)

    if not args.skip_rain:
      try:
        r = db.upsert_rain(conn, usgs_client.fetch_rain(a, b, session))
        total_rain += r
        msg += f"   rain rows: {r:>6}"
      except usgs_client.UsgsError as e:
        msg += "   rain rows: FAILED"
        failed_chunks.append((a, b, "rain", str(e)))
      time.sleep(0.5)

    print(msg, flush=True)

  print(f"\nDone. stage rows: {total_stage}, rain rows: {total_rain}")
  if failed_chunks:
    print(f"WARNING: {len(failed_chunks)} chunk(s) failed due to USGS errors:")
    for a, b, kind, _ in failed_chunks:
      print(f"  - {kind}: {a:%Y-%m-%d} -> {b:%Y-%m-%d}")
  if total_stage == 0:
    print(
        "WARNING: no stage data returned. Verify site 0217208135 / parameter"
        " 00065 on waterdata.usgs.gov."
    )
  if not args.skip_rain and total_rain == 0:
    print(
        "WARNING: rain station returned no 00045 data. Plan on Open-Meteo as"
        " the primary rain source (Phase 4)."
    )
  conn.close()


if __name__ == "__main__":
  main()
  