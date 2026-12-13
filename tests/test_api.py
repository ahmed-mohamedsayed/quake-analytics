"""HTTP contract: envelopes, validation, and the ingest token rules."""

from datetime import date

import pytest

from app import db
from app.config import get_settings

WINDOW = {"start": "2026-01-01", "end": "2026-01-10"}
TOKEN = {"X-Ingest-Token": "test-token"}

CSV = """code,name,country,region,latitude,longitude,elevation_m,installed_on
NEW1,New Station,Testland,Alpha,10.0,10.0,12,2020-01-01
"""


@pytest.fixture(autouse=True)
def _reset_settings_cache():
    yield
    get_settings.cache_clear()


def test_index_lists_the_endpoints(client):
    body = client.get("/").json()

    assert body["service"] == "quake-analytics"
    assert "GET /analytics/second-highest" in body["endpoints"]


def test_health_reports_the_row_count(client, dataset):
    body = client.get("/health").json()

    assert body == {"status": "ok", "database": "ok", "events": 7}


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/analytics/daily", {"min_magnitude": 0}),
        ("/analytics/top-events", {"n": 2}),
        ("/analytics/second-highest", {}),
        ("/analytics/stations", {"radius_km": 500}),
        ("/analytics/percentiles", {}),
        ("/analytics/streaks", {"min_magnitude": 4.0}),
    ],
)
def test_analytics_endpoints_share_one_envelope(client, dataset, path, params):
    response = client.get(path, params={**WINDOW, **params})

    assert response.status_code == 200
    body = response.json()
    assert body["window"] == WINDOW
    assert body["count"] == len(body["rows"])
    assert body["count"] > 0


def test_analytics_default_to_the_last_30_days(client):
    body = client.get("/analytics/daily").json()

    end = date.fromisoformat(body["window"]["end"])
    start = date.fromisoformat(body["window"]["start"])
    assert (end - start).days == 29


def test_start_after_end_is_rejected(client):
    response = client.get("/analytics/daily", params={"start": "2026-02-01", "end": "2026-01-01"})

    assert response.status_code == 422
    assert "start must be on or before end" in response.json()["detail"]


def test_window_is_capped(client):
    response = client.get("/analytics/daily", params={"start": "2024-01-01", "end": "2026-01-01"})

    assert response.status_code == 422
    assert "limited to" in response.json()["detail"]


@pytest.mark.parametrize(
    ("path", "params"),
    [
        ("/analytics/daily", {"min_magnitude": 11}),
        ("/analytics/top-events", {"n": 0}),
        ("/analytics/stations", {"radius_km": 0}),
        ("/analytics/streaks", {"limit": 500}),
    ],
)
def test_out_of_range_parameters_are_rejected(client, path, params):
    assert client.get(path, params=params).status_code == 422


# --- ingest -----------------------------------------------------------------


def test_ingest_without_a_token_is_rejected(client):
    assert client.post("/ingest/quakes").status_code == 401


def test_ingest_with_a_wrong_token_is_rejected(client):
    response = client.post("/ingest/quakes", headers={"X-Ingest-Token": "nope"})

    assert response.status_code == 401


def test_ingest_is_disabled_when_no_token_is_configured(client, monkeypatch):
    monkeypatch.delenv("INGEST_TOKEN", raising=False)
    get_settings.cache_clear()

    response = client.post("/ingest/quakes", headers=TOKEN)

    assert response.status_code == 503
    assert "disabled" in response.json()["detail"]


def test_quakes_ingest_delegates_and_returns_the_summary(client, monkeypatch):
    calls = {}

    def fake_ingest(start, end, min_magnitude):
        calls.update(start=start, end=end, min_magnitude=min_magnitude)
        return {"source": "usgs_api", "rows_read": 1, "rows_written": 1}

    monkeypatch.setattr("app.api.ingest_quakes", fake_ingest)

    response = client.post(
        "/ingest/quakes",
        params={"start": "2026-01-01", "end": "2026-01-02", "min_magnitude": 4.5},
        headers=TOKEN,
    )

    assert response.status_code == 200
    assert response.json()["rows_written"] == 1
    assert calls == {"start": date(2026, 1, 1), "end": date(2026, 1, 2), "min_magnitude": 4.5}


def test_stations_csv_upload(client):
    response = client.post(
        "/ingest/stations",
        content=CSV,
        headers={**TOKEN, "Content-Type": "text/csv"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["inserted"] == 1
    assert db.fetch_one("SELECT count(*)::int AS n FROM stations")["n"] == 1


def test_stations_csv_upload_rejects_a_broken_file(client):
    response = client.post(
        "/ingest/stations",
        content="code,name\nTOKY,Tokyo\n",
        headers={**TOKEN, "Content-Type": "text/csv"},
    )

    assert response.status_code == 422
    assert "missing required column" in response.json()["detail"]


def test_stations_csv_upload_rejects_an_empty_body(client):
    response = client.post("/ingest/stations", content="", headers=TOKEN)

    assert response.status_code == 422
    assert "Empty body" in response.json()["detail"]


def test_ingest_runs_are_listed_newest_first(client):
    client.post("/ingest/stations", content=CSV, headers={**TOKEN, "Content-Type": "text/csv"})
    client.post("/ingest/stations", content=CSV, headers={**TOKEN, "Content-Type": "text/csv"})

    rows = client.get("/ingest/runs", params={"limit": 2}).json()["rows"]

    assert len(rows) == 2
    assert rows[0]["id"] > rows[1]["id"]
    assert rows[0]["source"] == "stations_csv"
    assert rows[0]["status"] == "succeeded"
