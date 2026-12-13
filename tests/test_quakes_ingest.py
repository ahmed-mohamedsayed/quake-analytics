from datetime import date

import httpx
import pytest

from app import db
from app.ingest.quakes import derive_region, ingest_quakes, parse_feature

WINDOW = (date(2026, 11, 20), date(2026, 11, 21))


def client_returning(payload=None, status_code=200, record=None) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if record is not None:
            record.append(request)
        return httpx.Response(status_code, json=payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    ("place", "expected"),
    [
        ("17 km W of Sarangani, Philippines", "Philippines"),
        ("southeast of the Loyalty Islands", "southeast of the Loyalty Islands"),
        ("85 km ESE of Kyzyl-Eshme, Kyrgyzstan", "Kyrgyzstan"),
        ("", "Unknown"),
        (None, "Unknown"),
    ],
)
def test_derive_region(place, expected):
    assert derive_region(place) == expected


def test_parse_feature_maps_the_usgs_shape(usgs_fixture):
    row = parse_feature(usgs_fixture["features"][2])

    assert row["event_id"] == "us6000uc96"
    assert float(row["magnitude"]) == 5.2
    assert row["region"] == "Philippines"
    assert row["latitude"] == pytest.approx(5.4146)
    assert row["longitude"] == pytest.approx(125.3096)
    assert float(row["depth_km"]) == pytest.approx(83.124)
    assert row["occurred_at"].year == 2026


def test_parse_feature_rejects_rows_it_cannot_place():
    assert parse_feature({"id": None, "geometry": {"coordinates": [1, 2]}}) is None
    assert parse_feature({"id": "x", "geometry": {"coordinates": []}}) is None
    assert parse_feature({"id": "x", "geometry": {"coordinates": [1, 2]}, "properties": {}}) is None


def test_ingest_stores_events_and_their_region(usgs_fixture):
    summary = ingest_quakes(*WINDOW, 4.5, client=client_returning(usgs_fixture))

    assert summary["rows_read"] == 3
    assert summary["rows_written"] == 3
    assert summary["inserted"] == 3
    assert summary["rows_skipped"] == 0

    regions = {
        row["region"]
        for row in db.fetch_all("SELECT region FROM earthquakes")
    }
    assert regions == {
        "southeast of the Loyalty Islands",
        "Carlsberg Ridge",
        "Philippines",
    }


def test_ingest_is_idempotent_and_updates_revised_events(usgs_fixture):
    ingest_quakes(*WINDOW, 4.5, client=client_returning(usgs_fixture))

    revised = {
        **usgs_fixture,
        "features": [
            {
                **usgs_fixture["features"][0],
                "properties": {**usgs_fixture["features"][0]["properties"], "mag": 5.9},
            }
        ],
    }
    summary = ingest_quakes(*WINDOW, 4.5, client=client_returning(revised))

    assert summary["inserted"] == 0
    assert summary["updated"] == 1
    assert db.fetch_one("SELECT count(*)::int AS n FROM earthquakes")["n"] == 3

    row = db.fetch_one("SELECT magnitude FROM earthquakes WHERE event_id = 'us6000uc4v'")
    assert float(row["magnitude"]) == 5.9


def test_unusable_features_are_skipped_not_fatal(usgs_fixture):
    broken = {
        **usgs_fixture,
        "features": usgs_fixture["features"] + [{"id": "nogeo", "properties": {"time": 1}}],
    }

    summary = ingest_quakes(*WINDOW, 4.5, client=client_returning(broken))

    assert summary["rows_read"] == 4
    assert summary["rows_written"] == 3
    assert summary["rows_skipped"] == 1


def test_request_carries_the_window_and_threshold(usgs_fixture):
    requests: list[httpx.Request] = []
    ingest_quakes(*WINDOW, 4.5, client=client_returning(usgs_fixture, record=requests))

    params = requests[0].url.params
    assert params["starttime"] == "2026-11-20"
    assert params["endtime"] == "2026-11-22"  # end date is inclusive in the API
    assert params["minmagnitude"] == "4.5"
    assert params["format"] == "geojson"


def test_a_failed_fetch_is_recorded_as_a_failed_run():
    with pytest.raises(httpx.HTTPStatusError):
        ingest_quakes(*WINDOW, 4.5, client=client_returning({"error": "boom"}, status_code=500))

    run = db.fetch_one("SELECT status, error FROM ingest_runs ORDER BY id DESC LIMIT 1")
    assert run["status"] == "failed"
    assert "500" in run["error"]
    assert db.fetch_one("SELECT count(*)::int AS n FROM earthquakes")["n"] == 0
