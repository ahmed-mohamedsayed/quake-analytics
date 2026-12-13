import pytest

from app import db
from app.ingest.stations import ingest_stations_csv, parse_csv

GOOD_CSV = """code,name,country,region,latitude,longitude,elevation_m,installed_on
TOKY,Tokyo Bay,Japan,Japan,35.68,139.77,40,1998-04-12
LIMA,Lima,Peru,Peru,-12.05,-77.04,,
"""


def test_parse_csv_keeps_valid_rows_and_defaults_optional_fields():
    rows, rejected = parse_csv(GOOD_CSV)

    assert rejected == []
    assert [row.code for row in rows] == ["TOKY", "LIMA"]
    assert rows[1].elevation_m == 0
    assert rows[1].installed_on is None


def test_parse_csv_reports_missing_columns():
    with pytest.raises(ValueError, match="missing required column"):
        parse_csv("code,name\nTOKY,Tokyo\n")


def test_parse_csv_rejects_impossible_coordinates():
    bad = GOOD_CSV + "BAD1,Bad Place,Nowhere,Nowhere,123.0,0.0,0,\n"

    rows, rejected = parse_csv(bad)

    assert [row.code for row in rows] == ["TOKY", "LIMA"]
    assert len(rejected) == 1
    assert rejected[0]["code"] == "BAD1"
    assert rejected[0]["errors"][0]["field"] == "latitude"


def test_ingest_is_idempotent():
    first = ingest_stations_csv(GOOD_CSV)
    assert first["inserted"] == 2
    assert first["updated"] == 0

    second = ingest_stations_csv(GOOD_CSV)
    assert second["inserted"] == 0
    assert second["updated"] == 2

    assert db.fetch_one("SELECT count(*)::int AS n FROM stations")["n"] == 2


def test_ingest_updates_changed_values():
    ingest_stations_csv(GOOD_CSV)
    ingest_stations_csv(GOOD_CSV.replace("Tokyo Bay", "Tokyo Bay North"))

    row = db.fetch_one("SELECT name FROM stations WHERE code = 'TOKY'")
    assert row["name"] == "Tokyo Bay North"


def test_ingest_records_a_run_per_attempt():
    ingest_stations_csv(GOOD_CSV)
    ingest_stations_csv(GOOD_CSV)

    runs = db.fetch_all("SELECT source, status, rows_read, rows_written FROM ingest_runs ORDER BY id")
    assert [run["source"] for run in runs] == ["stations_csv", "stations_csv"]
    assert all(run["status"] == "succeeded" for run in runs)
    assert runs[0]["rows_read"] == 2
    assert runs[0]["rows_written"] == 2


def test_skipped_rows_are_counted_in_the_run():
    summary = ingest_stations_csv(GOOD_CSV + "BAD1,Bad Place,Nowhere,Nowhere,123.0,0.0,0,\n")

    assert summary["rows_read"] == 3
    assert summary["rows_written"] == 2
    run = db.fetch_one("SELECT rows_skipped FROM ingest_runs ORDER BY id DESC LIMIT 1")
    assert run["rows_skipped"] == 1
