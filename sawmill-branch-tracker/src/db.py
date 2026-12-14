"""SQLite storage layer. Timestamps are stored as UTC ISO-8601 strings ('...Z')."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS gauge_readings (
    timestamp   TEXT PRIMARY KEY,
    stage_ft    REAL NOT NULL,
    provisional INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS rain_readings (
    timestamp   TEXT PRIMARY KEY,
    precip_in   REAL NOT NULL,
    provisional INTEGER NOT NULL DEFAULT 0
);
-- Populated in Phase 3
CREATE TABLE IF NOT EXISTS storm_events (
    event_id         INTEGER PRIMARY KEY AUTOINCREMENT,
    start_ts         TEXT NOT NULL,
    peak_ts          TEXT NOT NULL,
    end_ts           TEXT NOT NULL,
    duration_hr      REAL,
    baseline_ft      REAL,
    peak_stage_ft    REAL,
    net_rise_ft      REAL,
    total_rain_in    REAL,
    peak_1hr_rain_in REAL,
    lag_minutes      REAL
);
"""


def connect(path: Path | str = config.DB_PATH) -> sqlite3.Connection:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    init_db(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def _ts_strings(index: pd.DatetimeIndex) -> list[str]:
    return list(index.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ"))

def _upsert(conn, table: str, col: str, df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    rows = list(zip(_ts_strings(df.index), df[col].astype(float), df["provisional"].astype(int)))
    conn.executemany(
        f"INSERT OR REPLACE INTO {table} (timestamp, {col}, provisional) VALUES (?, ?, ?)", rows)
    conn.commit()
    return len(rows)

def upsert_gauge(conn, df: pd.DataFrame) -> int:
    return _upsert(conn, "gauge_readings", "stage_ft", df)


def upsert_rain(conn, df: pd.DataFrame) -> int:
    return _upsert(conn, "rain_readings", "precip_in", df)

def latest_timestamp(conn, table: str = "gauge_readings") -> pd.Timestamp | None:
    row = conn.execute(f"SELECT MAX(timestamp) FROM {table}").fetchone()
    return pd.Timestamp(row[0]) if row and row[0] else None

def _read(conn, table: str, since: pd.Timestamp | None) -> pd.DataFrame:
    q, args = f"SELECT * FROM {table}", ()
    if since is not None:
        q += " WHERE timestamp >= ?"
        args = (since.tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ"),)
    df = pd.read_sql_query(q + " ORDER BY timestamp", conn, params=args)
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
    df["provisional"] = df["provisional"].astype(bool)
    return df.set_index("timestamp")


def read_gauge(conn, since: pd.Timestamp | None = None) -> pd.DataFrame:
    return _read(conn, "gauge_readings", since)


def read_rain(conn, since: pd.Timestamp | None = None) -> pd.DataFrame:
    return _read(conn, "rain_readings", since)

# All time extremes
def records(conn) -> dict:
    hi = conn.execute("SELECT timestamp, stage_ft FROM gauge_readings ORDER BY stage_ft DESC LIMIT 1").fetchone()
    lo = conn.execute("SELECT timestamp, stage_ft FROM gauge_readings ORDER BY stage_ft ASC LIMIT 1").fetchone()
    first = conn.execute("SELECT MIN(timestamp), COUNT(*) FROM gauge_readings").fetchone()
    if not hi:
        return {}
    return {
        "max_ft": hi[1], "max_ts": pd.Timestamp(hi[0]),
        "min_ft": lo[1], "min_ts": pd.Timestamp(lo[0]),
        "first_ts": pd.Timestamp(first[0]), "n_rows": first[1],
    }
