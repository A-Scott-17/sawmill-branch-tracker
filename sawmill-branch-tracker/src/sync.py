"""Incremental sync: fetch only what's new since the last stored reading."""
from __future__ import annotations

import logging

import pandas as pd

from . import config, db, usgs_client

log = logging.getLogger(__name__)


def sync(conn=None, now: pd.Timestamp | None = None) -> dict:
    """Pull the delta (with a small lookback to refresh provisional values) and upsert it."""
    own_conn = conn is None
    conn = conn or db.connect()
    try:
        last = db.latest_timestamp(conn, "gauge_readings")
        if last is None:
            raise RuntimeError("Database is empty. Run `python backfill.py` first.")
        now = now or pd.Timestamp.now(tz="UTC")
        start = last - pd.Timedelta(hours=config.SYNC_LOOKBACK_HOURS)
        session = usgs_client.make_session()

        result = {"stage_rows": 0, "rain_rows": 0, "rain_error": None}
        result["stage_rows"] = db.upsert_gauge(conn, usgs_client.fetch_stage(start, now, session))
        try:
            result["rain_rows"] = db.upsert_rain(conn, usgs_client.fetch_rain(start, now, session))
        except usgs_client.UsgsError as e:  # rain is non-critical
            result["rain_error"] = str(e)
            log.warning("Rain sync failed: %s", e)
        return result
    finally:
        if own_conn:
            conn.close()
