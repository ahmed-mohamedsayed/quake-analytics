import pytest

from app import db
from app.migrate import apply_migrations


def test_migrations_are_recorded_and_idempotent():
    # conftest already applied them for the session.
    assert apply_migrations() == []

    names = {
        row["name"]
        for row in db.fetch_all("SELECT name FROM schema_migrations ORDER BY name")
    }
    assert names == {"001_schema.sql", "002_functions.sql"}


def test_core_tables_exist():
    rows = db.fetch_all(
        "SELECT table_name FROM information_schema.tables"
        " WHERE table_schema = 'public' ORDER BY table_name"
    )
    tables = {row["table_name"] for row in rows}
    assert {"stations", "earthquakes", "ingest_runs", "schema_migrations"} <= tables


@pytest.mark.parametrize(
    ("lat1", "lon1", "lat2", "lon2", "expected"),
    [
        (10.0, 10.0, 10.0, 10.0, 0.0),        # same point
        (0.0, 0.0, 0.0, 1.0, 111.19),         # one degree of longitude at the equator
        (10.0, 10.0, 10.0, 20.0, 1094.6),     # one degree of longitude at 10N
    ],
)
def test_distance_km_is_a_great_circle(lat1, lon1, lat2, lon2, expected):
    row = db.fetch_one(
        "SELECT round(distance_km(%(lat1)s, %(lon1)s, %(lat2)s, %(lon2)s)::numeric, 2) AS km",
        {"lat1": lat1, "lon1": lon1, "lat2": lat2, "lon2": lon2},
    )
    assert float(row["km"]) == pytest.approx(expected, abs=0.5)


def test_constraints_reject_impossible_coordinates():
    import psycopg

    with pytest.raises(psycopg.errors.CheckViolation):
        with db.connection() as conn:
            conn.execute(
                "INSERT INTO stations (code, name, country, region, latitude, longitude)"
                " VALUES ('BAD', 'Bad', 'Nowhere', 'Nowhere', 120, 0)"
            )
