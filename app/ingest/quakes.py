"""Load earthquake events from the public USGS FDSN API.

No API key, GeoJSON out, a documented query string in. The loader is idempotent:
the USGS event id is the natural key, and a re-run of an overlapping window
updates the rows it already has instead of duplicating them. That matters
because a catalogue entry gets revised for days after an event (magnitude
refined, depth corrected), so "upsert the latest version" is the correct
behaviour, not "insert once and never look again".
"""

from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
import psycopg
from psycopg.types.json import Json

from app import db
from app.config import get_settings
from app.ingest.runs import ingest_run

UPSERT = """
INSERT INTO earthquakes (
    event_id, occurred_at, updated_at, magnitude, magnitude_type, place, region,
    latitude, longitude, depth_km, significance, alert, tsunami, review_status,
    network, payload
) VALUES (
    %(event_id)s, %(occurred_at)s, %(updated_at)s, %(magnitude)s, %(magnitude_type)s,
    %(place)s, %(region)s, %(latitude)s, %(longitude)s, %(depth_km)s, %(significance)s,
    %(alert)s, %(tsunami)s, %(review_status)s, %(network)s, %(payload)s
)
ON CONFLICT (event_id) DO UPDATE
   SET occurred_at    = EXCLUDED.occurred_at,
       updated_at     = EXCLUDED.updated_at,
       magnitude      = EXCLUDED.magnitude,
       magnitude_type = EXCLUDED.magnitude_type,
       place          = EXCLUDED.place,
       region         = EXCLUDED.region,
       latitude       = EXCLUDED.latitude,
       longitude      = EXCLUDED.longitude,
       depth_km       = EXCLUDED.depth_km,
       significance   = EXCLUDED.significance,
       alert          = EXCLUDED.alert,
       tsunami        = EXCLUDED.tsunami,
       review_status  = EXCLUDED.review_status,
       network        = EXCLUDED.network,
       payload        = EXCLUDED.payload,
       ingested_at    = now()
RETURNING (xmax = 0) AS inserted
"""


def derive_region(place: str | None) -> str:
    """USGS place strings look like "85 km ESE of Kyzyl-Eshme, Kyrgyzstan".

    The last comma-separated segment is the country or region, which is the
    grouping the analytics use. A place with no comma ("Off the coast of Oregon")
    is its own region. This is a documented heuristic, not a geocoder.
    """
    if not place:
        return "Unknown"
    region = place.rsplit(",", 1)[-1].strip()
    return region or "Unknown"


def _to_datetime(epoch_ms: Any) -> datetime | None:
    if epoch_ms is None:
        return None
    return datetime.fromtimestamp(float(epoch_ms) / 1000, tz=timezone.utc)


def parse_feature(feature: dict[str, Any]) -> dict[str, Any] | None:
    """Turn one GeoJSON feature into a row, or None if it cannot be stored."""
    event_id = feature.get("id")
    geometry = feature.get("geometry") or {}
    coordinates = geometry.get("coordinates") or []
    properties = feature.get("properties") or {}

    if not event_id or len(coordinates) < 2:
        return None
    occurred_at = _to_datetime(properties.get("time"))
    if occurred_at is None:
        return None

    return {
        "event_id": event_id,
        "occurred_at": occurred_at,
        "updated_at": _to_datetime(properties.get("updated")),
        "magnitude": properties.get("mag"),
        "magnitude_type": properties.get("magType"),
        "place": properties.get("place"),
        "region": derive_region(properties.get("place")),
        "latitude": coordinates[1],
        "longitude": coordinates[0],
        "depth_km": coordinates[2] if len(coordinates) > 2 else None,
        "significance": properties.get("sig"),
        "alert": properties.get("alert"),
        "tsunami": bool(properties.get("tsunami", 0)),
        "review_status": properties.get("status"),
        "network": properties.get("net"),
        "payload": Json(feature),
    }


def fetch_features(
    client: httpx.Client,
    start: date,
    end: date,
    min_magnitude: float,
) -> list[dict[str, Any]]:
    settings = get_settings()
    params = {
        "format": "geojson",
        "starttime": start.isoformat(),
        "endtime": (end + timedelta(days=1)).isoformat(),
        "minmagnitude": min_magnitude,
        "orderby": "time",
        "limit": settings.usgs_page_limit,
    }
    response = client.get(settings.usgs_url, params=params, timeout=settings.usgs_timeout_seconds)
    response.raise_for_status()
    return response.json().get("features", [])


def upsert_events(conn: psycopg.Connection, rows: list[dict[str, Any]]) -> tuple[int, int]:
    inserted = updated = 0
    with conn.cursor() as cur:
        for row in rows:
            cur.execute(UPSERT, row)
            if cur.fetchone()["inserted"]:
                inserted += 1
            else:
                updated += 1
    return inserted, updated


def ingest_quakes(
    start: date,
    end: date,
    min_magnitude: float = 4.0,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Fetch a window from USGS and upsert it. Returns a summary."""
    settings = get_settings()
    owns_client = client is None

    with ingest_run(
        "usgs_api",
        {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "min_magnitude": min_magnitude,
            "url": settings.usgs_url,
        },
    ) as stats:
        if owns_client:
            client = httpx.Client()
        try:
            features = fetch_features(client, start, end, min_magnitude)
        finally:
            if owns_client:
                client.close()

        rows = [row for row in (parse_feature(feature) for feature in features) if row]
        stats["rows_read"] = len(features)
        stats["rows_skipped"] = len(features) - len(rows)

        with db.connection() as conn:
            inserted, updated = upsert_events(conn, rows)
        stats["rows_written"] = inserted + updated

    return {
        "source": "usgs_api",
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "min_magnitude": min_magnitude,
        "rows_read": stats["rows_read"],
        "rows_written": stats["rows_written"],
        "rows_skipped": stats["rows_skipped"],
        "inserted": inserted,
        "updated": updated,
        "truncated": stats["rows_read"] >= settings.usgs_page_limit,
    }
