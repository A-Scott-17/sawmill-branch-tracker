"""USGS Instantaneous Values (IV) client: fetch, parse, clean, resample."""
from __future__ import annotations

import logging
import time
from typing import Iterator

import pandas as pd
import requests

from . import config

log = logging.getLogger(__name__)


class UsgsError(RuntimeError):
    """Raised when USGS cannot be reached after all retries."""


def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": config.USER_AGENT, "Accept": "application/json"})
    return s


def _empty(value_col: str) -> pd.DataFrame:
    idx = pd.DatetimeIndex([], tz="UTC", name="timestamp")
    return pd.DataFrame({value_col: pd.Series([], dtype="float64"),
                         "provisional": pd.Series([], dtype="bool")}, index=idx)


def parse_iv_json(payload: dict, value_col: str) -> pd.DataFrame:
    """Turn a USGS IV JSON payload into a UTC-indexed DataFrame.

    Drops no-data sentinels (-999999) and flags provisional readings
    (qualifier 'P') in a separate boolean column.
    """
    rows = []
    for ts in payload.get("value", {}).get("timeSeries", []):
        try:
            nodata = float(ts["variable"].get("noDataValue", config.NO_DATA_SENTINEL))
        except (TypeError, ValueError):
            nodata = config.NO_DATA_SENTINEL
        for block in ts.get("values", []):
            for item in block.get("value", []):
                try:
                    v = float(item["value"])
                except (KeyError, TypeError, ValueError):
                    continue
                if v == nodata or v == config.NO_DATA_SENTINEL:
                    continue
                rows.append((item["dateTime"], v, "P" in item.get("qualifiers", [])))
    if not rows:
        return _empty(value_col)

    df = pd.DataFrame(rows, columns=["timestamp", value_col, "provisional"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True, format="ISO8601")
    df = (df.drop_duplicates("timestamp", keep="last")
            .set_index("timestamp").sort_index())
    return df


def resample_15min(df: pd.DataFrame, value_col: str, how: str) -> pd.DataFrame:
    """Snap readings onto a 15-minute grid. how='mean' for stage, 'sum' for rain."""
    if df.empty:
        return df
    if how == "sum":
        vals = df[value_col].resample(config.FREQ).apply(lambda s: s.sum(min_count=1))
    else:
        vals = df[value_col].resample(config.FREQ).mean()
    prov = df["provisional"].astype(int).resample(config.FREQ).max()
    out = pd.DataFrame({value_col: vals, "provisional": prov}).dropna(subset=[value_col])
    out["provisional"] = out["provisional"].fillna(0).astype(bool)
    out.index.name = "timestamp"
    return out


def _fmt(ts: pd.Timestamp) -> str:
    return ts.tz_convert("UTC").strftime("%Y-%m-%dT%H:%MZ")


def _request(session: requests.Session, params: dict) -> dict | None:
    last_err: Exception | None = None
    for attempt in range(config.MAX_RETRIES):
        try:
            r = session.get(config.USGS_IV_URL, params=params, timeout=config.REQUEST_TIMEOUT_S)
            if r.status_code == 404:  # USGS uses 404 for "no data for this site/param/range"
                return None
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            last_err = e
            wait = 2 ** attempt
            log.warning("USGS request failed (%s); retry %d/%d in %ds",
                        e, attempt + 1, config.MAX_RETRIES, wait)
            time.sleep(wait)
    raise UsgsError(f"USGS request failed after {config.MAX_RETRIES} attempts: {last_err}")


def fetch_range(site: str, param: str, value_col: str, start: pd.Timestamp,
                end: pd.Timestamp, how: str, session: requests.Session | None = None) -> pd.DataFrame:
    """Fetch one date range for one site/parameter and return a clean 15-min frame."""
    session = session or make_session()
    params = {
        "format": "json",
        "sites": site,
        "parameterCd": param,
        "startDT": _fmt(start),
        "endDT": _fmt(end),
        "siteStatus": "all",
    }
    payload = _request(session, params)
    if payload is None:
        return _empty(value_col)
    return resample_15min(parse_iv_json(payload, value_col), value_col, how)


def date_chunks(start: pd.Timestamp, end: pd.Timestamp,
                days: int = config.CHUNK_DAYS) -> Iterator[tuple[pd.Timestamp, pd.Timestamp]]:
    cur = start
    step = pd.Timedelta(days=days)
    while cur < end:
        nxt = min(cur + step, end)
        yield cur, nxt
        cur = nxt


def fetch_stage(start, end, session=None) -> pd.DataFrame:
    return fetch_range(config.STAGE_SITE, config.STAGE_PARAM, "stage_ft", start, end, "mean", session)


def fetch_rain(start, end, session=None) -> pd.DataFrame:
    return fetch_range(config.RAIN_SITE, config.RAIN_PARAM, "precip_in", start, end, "sum", session)
