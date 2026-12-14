import pandas as pd

from src import db, usgs_client


def make_payload(values, nodata=-999999.0):
    return {"value": {"timeSeries": [{
        "variable": {"noDataValue": nodata},
        "values": [{"value": values}],
    }]}}


def test_parse_drops_nodata_and_flags_provisional():
    payload = make_payload([
        {"value": "3.01", "qualifiers": ["P"], "dateTime": "2024-06-01T00:00:00.000-04:00"},
        {"value": "-999999", "qualifiers": ["P"], "dateTime": "2024-06-01T00:05:00.000-04:00"},
        {"value": "3.05", "qualifiers": ["A"], "dateTime": "2024-06-01T00:10:00.000-04:00"},
    ])
    df = usgs_client.parse_iv_json(payload, "stage_ft")
    assert len(df) == 2
    assert str(df.index.tz) == "UTC"
    assert df.index[0] == pd.Timestamp("2024-06-01T04:00:00Z")
    assert df["provisional"].tolist() == [True, False]


def test_parse_empty_payload():
    assert usgs_client.parse_iv_json({"value": {"timeSeries": []}}, "stage_ft").empty


def test_resample_mean_and_sum():
    payload = make_payload([
        {"value": "1.0", "qualifiers": ["A"], "dateTime": "2024-06-01T00:00:00Z"},
        {"value": "3.0", "qualifiers": ["A"], "dateTime": "2024-06-01T00:05:00Z"},
        {"value": "2.0", "qualifiers": ["P"], "dateTime": "2024-06-01T00:20:00Z"},
    ])
    raw = usgs_client.parse_iv_json(payload, "x")
    mean = usgs_client.resample_15min(raw, "x", "mean")
    assert mean["x"].tolist() == [2.0, 2.0]
    assert mean["provisional"].tolist() == [False, True]
    total = usgs_client.resample_15min(raw, "x", "sum")
    assert total["x"].tolist() == [4.0, 2.0]


def test_date_chunks_cover_range():
    s, e = pd.Timestamp("2023-05-01", tz="UTC"), pd.Timestamp("2023-12-01", tz="UTC")
    chunks = list(usgs_client.date_chunks(s, e))
    assert chunks[0][0] == s and chunks[-1][1] == e
    assert all(a[1] == b[0] for a, b in zip(chunks, chunks[1:]))


def test_db_roundtrip_and_upsert(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    payload = make_payload([
        {"value": "3.0", "qualifiers": ["P"], "dateTime": "2024-06-01T00:00:00Z"},
        {"value": "3.2", "qualifiers": ["A"], "dateTime": "2024-06-01T00:15:00Z"},
    ])
    df = usgs_client.resample_15min(usgs_client.parse_iv_json(payload, "stage_ft"), "stage_ft", "mean")
    assert db.upsert_gauge(conn, df) == 2
    assert db.upsert_gauge(conn, df) == 2          # re-insert must not duplicate
    out = db.read_gauge(conn)
    assert len(out) == 2 and out["stage_ft"].tolist() == [3.0, 3.2]
    assert db.latest_timestamp(conn) == pd.Timestamp("2024-06-01T00:15:00Z")
