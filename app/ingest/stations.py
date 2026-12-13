"""Load the station reference data from CSV.

The CSV is small and changes rarely, so the loader is a plain parse-and-upsert
keyed on the station code: running it twice leaves the same rows, and fixing a
typo in the file is just another run.

Bad rows are skipped and reported rather than aborting the load. One broken line
in a hand-maintained CSV should not stop the other thirty stations from landing.
"""

import csv
import io
from datetime import date

import psycopg
from pydantic import BaseModel, Field, ValidationError

from app import db
from app.ingest.runs import ingest_run

REQUIRED_COLUMNS = {
    "code",
    "name",
    "country",
    "region",
    "latitude",
    "longitude",
}


class StationRow(BaseModel):
    code: str = Field(min_length=2, max_length=16)
    name: str = Field(min_length=1, max_length=120)
    country: str = Field(min_length=1, max_length=80)
    region: str = Field(min_length=1, max_length=80)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    elevation_m: int = 0
    installed_on: date | None = None


UPSERT = """
INSERT INTO stations (code, name, country, region, latitude, longitude, elevation_m, installed_on)
VALUES (%(code)s, %(name)s, %(country)s, %(region)s, %(latitude)s, %(longitude)s,
        %(elevation_m)s, %(installed_on)s)
ON CONFLICT (code) DO UPDATE
   SET name = EXCLUDED.name,
       country = EXCLUDED.country,
       region = EXCLUDED.region,
       latitude = EXCLUDED.latitude,
       longitude = EXCLUDED.longitude,
       elevation_m = EXCLUDED.elevation_m,
       installed_on = EXCLUDED.installed_on,
       updated_at = now()
RETURNING (xmax = 0) AS inserted
"""


def parse_csv(text: str) -> tuple[list[StationRow], list[dict]]:
    """Return (valid rows, rejected rows with the reason)."""
    reader = csv.DictReader(io.StringIO(text))
    header = set(reader.fieldnames or [])
    missing = REQUIRED_COLUMNS - header
    if missing:
        raise ValueError(f"CSV is missing required column(s): {', '.join(sorted(missing))}")

    rows: list[StationRow] = []
    rejected: list[dict] = []

    for line_number, raw in enumerate(reader, start=2):
        fields = {
            key: (value.strip() if isinstance(value, str) else value)
            for key, value in raw.items()
            if key in StationRow.model_fields
        }
        # An empty optional cell should mean "unset", not "invalid date".
        for optional in ("elevation_m", "installed_on"):
            if fields.get(optional) in ("", None):
                fields.pop(optional, None)
        try:
            rows.append(StationRow(**fields))
        except ValidationError as exc:
            rejected.append(
                {
                    "line": line_number,
                    "code": raw.get("code"),
                    "errors": [
                        {"field": ".".join(str(part) for part in err["loc"]), "message": err["msg"]}
                        for err in exc.errors(include_url=False)
                    ],
                }
            )

    return rows, rejected


def upsert_stations(conn: psycopg.Connection, rows: list[StationRow]) -> tuple[int, int]:
    inserted = updated = 0
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(UPSERT, row.model_dump())
            if cur.fetchone()["inserted"]:
                inserted += 1
            else:
                updated += 1
    return inserted, updated


def ingest_stations_csv(text: str) -> dict:
    """Parse, validate and upsert a stations CSV. Returns a summary."""
    rows, rejected = parse_csv(text)

    with ingest_run("stations_csv", {"rows_in_file": len(rows) + len(rejected)}) as stats:
        stats["rows_read"] = len(rows) + len(rejected)
        stats["rows_skipped"] = len(rejected)
        with db.connection() as conn:
            inserted, updated = upsert_stations(conn, rows)
        stats["rows_written"] = inserted + updated

    return {
        "source": "stations_csv",
        "rows_read": stats["rows_read"],
        "rows_written": stats["rows_written"],
        "inserted": inserted,
        "updated": updated,
        "rejected": rejected,
    }
