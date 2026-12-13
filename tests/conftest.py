"""Test setup.

Two things matter here:

1. The database URL is set before anything from ``app`` is imported, because
   ``app.config`` caches its settings and ``app.db`` builds its pool from them.
2. The test database is created on demand and every test starts from empty
   tables, so each assertion sees only the rows the test itself inserted.

Point TEST_DATABASE_URL at any Postgres you can create databases on.
"""

import os
from pathlib import Path

import psycopg
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/quake_analytics_test"
)

os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["INGEST_TOKEN"] = "test-token"

from app import db  # noqa: E402  (import after the environment is set)
from app.migrate import apply_migrations  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _ensure_database(url: str) -> None:
    params = psycopg.conninfo.conninfo_to_dict(url)
    target = params["dbname"]
    maintenance = {**params, "dbname": "postgres"}
    with psycopg.connect(**maintenance, autocommit=True) as conn:
        exists = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (target,)
        ).fetchone()
        if not exists:
            conn.execute(f'CREATE DATABASE "{target}"')


@pytest.fixture(scope="session", autouse=True)
def database():
    _ensure_database(TEST_DATABASE_URL)
    apply_migrations(TEST_DATABASE_URL)
    yield
    db.close_pool()


@pytest.fixture(autouse=True)
def clean_tables(database):
    with db.connection() as conn:
        conn.execute("TRUNCATE earthquakes, stations, ingest_runs RESTART IDENTITY CASCADE")
    yield


@pytest.fixture
def client():
    """TestClient with the app's lifespan running, so the pool is opened."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def usgs_fixture() -> dict:
    import json

    return json.loads((FIXTURES / "usgs_sample.json").read_text())


# --- a small, hand-built dataset with known answers -------------------------
#
# Window 2026-01-01 .. 2026-01-10. Events sit at known offsets from a station so
# the distance join has an unambiguous answer (depth is given in brackets):
#
#   Alpha  01: 5.0 (0 km, 10 km deep)    02: 6.0 (~99 km, 100 km deep)
#          03: 4.0 (~400 km, 400 km deep) 05: 6.0 (0 km)   06: 3.0 (0 km)
#   Beta   04: 4.5 (0 km, 50 km deep)    08: 5.5 (~250 km, 250 km deep)

STATIONS = [
    ("ALPH", "Alpha Ridge", "Testland", "Alpha", 10.0, 10.0),
    ("BETA", "Beta Trench", "Testland", "Beta", -20.0, -60.0),
    ("QUIT", "Quiet Point", "Testland", "Nowhere", 50.0, 50.0),
]

QUAKES = [
    ("ev-a1", "2026-01-01 12:00+00", 5.0, 10.0, 10.0, 10.0, "Alpha"),
    ("ev-a2", "2026-01-02 12:00+00", 6.0, 100.0, 10.0, 10.9, "Alpha"),
    ("ev-a3", "2026-01-03 12:00+00", 4.0, 400.0, 13.6, 10.0, "Alpha"),
    ("ev-a4", "2026-01-05 12:00+00", 6.0, 10.0, 10.0, 10.0, "Alpha"),
    ("ev-a5", "2026-01-06 12:00+00", 3.0, 10.0, 10.0, 10.0, "Alpha"),
    ("ev-b1", "2026-01-04 12:00+00", 4.5, 50.0, -20.0, -60.0, "Beta"),
    ("ev-b2", "2026-01-08 12:00+00", 5.5, 250.0, -22.25, -60.0, "Beta"),
]


@pytest.fixture
def dataset():
    with db.connection() as conn:
        for code, name, country, region, lat, lon in STATIONS:
            conn.execute(
                "INSERT INTO stations (code, name, country, region, latitude, longitude)"
                " VALUES (%s, %s, %s, %s, %s, %s)",
                (code, name, country, region, lat, lon),
            )
        for event_id, occurred_at, magnitude, depth, lat, lon, region in QUAKES:
            conn.execute(
                "INSERT INTO earthquakes (event_id, occurred_at, magnitude, depth_km,"
                " latitude, longitude, region, payload)"
                " VALUES (%s, %s, %s, %s, %s, %s, %s, '{}'::jsonb)",
                (event_id, occurred_at, magnitude, depth, lat, lon, region),
            )
    return None
