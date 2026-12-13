"""HTTP surface: two ingest endpoints and six analytical ones.

The analytical endpoints are thin on purpose. Each one resolves its date window,
runs one named query from sql/, and returns the rows. No business logic lives
here, which is why the SQL files can be tested and explained on their own.
"""

import secrets
from contextlib import asynccontextmanager
from datetime import date, timedelta

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool

from app import db
from app.config import get_settings
from app.ingest.quakes import ingest_quakes
from app.ingest.stations import ingest_stations_csv
from app.queries import get_query


@asynccontextmanager
async def lifespan(_: FastAPI):
    db.get_pool()
    yield
    db.close_pool()


app = FastAPI(
    title="Quake Analytics API",
    version="1.0.0",
    summary="Seismic events from the USGS catalogue, answered with SQL.",
    lifespan=lifespan,
)


def resolve_window(start: date | None, end: date | None) -> tuple[date, date]:
    """Default to the last N days and refuse silly windows."""
    settings = get_settings()
    end = end or date.today()
    start = start or end - timedelta(days=settings.default_window_days - 1)
    if start > end:
        raise HTTPException(422, "start must be on or before end")
    if (end - start).days + 1 > settings.max_window_days:
        raise HTTPException(
            422,
            f"window is limited to {settings.max_window_days} days",
        )
    return start, end


def require_ingest_token(
    x_ingest_token: str | None = Header(default=None, alias="X-Ingest-Token"),
) -> None:
    """Ingest over HTTP only works when INGEST_TOKEN is set, and then only with it."""
    expected = get_settings().ingest_token
    if not expected:
        raise HTTPException(
            503,
            "Ingest over HTTP is disabled. Set INGEST_TOKEN to enable it.",
        )
    if not x_ingest_token or not secrets.compare_digest(x_ingest_token, expected):
        raise HTTPException(401, "Invalid or missing X-Ingest-Token")


def envelope(start: date, end: date, rows: list[dict], **filters) -> dict:
    return {
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "filters": filters,
        "count": len(rows),
        "rows": rows,
    }


@app.get("/", tags=["meta"])
def index() -> dict:
    return {
        "service": "quake-analytics",
        "endpoints": {
            "GET /health": "liveness and database check",
            "GET /analytics/daily": "daily counts, 7-day rolling mean, day-over-day change",
            "GET /analytics/top-events": "top N events per region (row_number)",
            "GET /analytics/second-highest": "second-strongest event per region (dense_rank)",
            "GET /analytics/stations": "per-station activity within a radius (lateral join)",
            "GET /analytics/percentiles": "median and p90 magnitude per depth band",
            "GET /analytics/streaks": "longest run of consecutive active days",
            "POST /ingest/stations": "load a stations CSV (needs X-Ingest-Token)",
            "POST /ingest/quakes": "pull a window from the USGS API (needs X-Ingest-Token)",
            "GET /ingest/runs": "recent ingest attempts",
        },
    }


@app.get("/health", tags=["meta"])
def health() -> dict:
    row = db.fetch_one("SELECT count(*)::int AS events FROM earthquakes")
    return {"status": "ok", "database": "ok", "events": row["events"] if row else None}


@app.get("/analytics/daily", tags=["analytics"])
def daily_activity(
    start: date | None = None,
    end: date | None = None,
    region: str | None = None,
    min_magnitude: float = Query(0.0, ge=0, le=10),
) -> dict:
    start, end = resolve_window(start, end)
    rows = db.fetch_all(
        get_query("daily_activity"),
        {
            "start": start,
            "end": end,
            "region": region,
            "min_magnitude": min_magnitude,
        },
    )
    return envelope(start, end, rows, region=region, min_magnitude=min_magnitude)


@app.get("/analytics/top-events", tags=["analytics"])
def top_events(
    start: date | None = None,
    end: date | None = None,
    region: str | None = None,
    min_magnitude: float = Query(0.0, ge=0, le=10),
    n: int = Query(3, ge=1, le=20),
) -> dict:
    start, end = resolve_window(start, end)
    rows = db.fetch_all(
        get_query("top_events_per_region"),
        {
            "start": start,
            "end": end,
            "region": region,
            "min_magnitude": min_magnitude,
            "n": n,
        },
    )
    return envelope(start, end, rows, region=region, min_magnitude=min_magnitude, n=n)


@app.get("/analytics/second-highest", tags=["analytics"])
def second_highest(start: date | None = None, end: date | None = None, region: str | None = None) -> dict:
    start, end = resolve_window(start, end)
    rows = db.fetch_all(
        get_query("second_highest_per_region"), {"start": start, "end": end, "region": region}
    )
    return envelope(start, end, rows, region=region)


@app.get("/analytics/stations", tags=["analytics"])
def station_activity(
    start: date | None = None,
    end: date | None = None,
    radius_km: float | None = Query(None, gt=0, le=20000),
) -> dict:
    settings = get_settings()
    start, end = resolve_window(start, end)
    radius = radius_km or settings.station_radius_km
    rows = db.fetch_all(
        get_query("station_activity"), {"start": start, "end": end, "radius_km": radius}
    )
    return envelope(start, end, rows, radius_km=radius)


@app.get("/analytics/percentiles", tags=["analytics"])
def magnitude_percentiles(
    start: date | None = None, end: date | None = None, region: str | None = None
) -> dict:
    start, end = resolve_window(start, end)
    rows = db.fetch_all(
        get_query("magnitude_percentiles"), {"start": start, "end": end, "region": region}
    )
    return envelope(start, end, rows, region=region)


@app.get("/analytics/streaks", tags=["analytics"])
def activity_streaks(
    start: date | None = None,
    end: date | None = None,
    min_magnitude: float = Query(4.5, ge=0, le=10),
    limit: int = Query(5, ge=1, le=50),
) -> dict:
    start, end = resolve_window(start, end)
    rows = db.fetch_all(
        get_query("activity_streaks"),
        {"start": start, "end": end, "min_magnitude": min_magnitude, "limit": limit},
    )
    return envelope(start, end, rows, min_magnitude=min_magnitude, limit=limit)


@app.post("/ingest/stations", tags=["ingest"], dependencies=[Depends(require_ingest_token)])
async def ingest_stations(request: Request) -> dict:
    """POST the CSV itself as the body: curl --data-binary @data/stations.csv."""
    body = (await request.body()).decode("utf-8")
    if not body.strip():
        raise HTTPException(
            422,
            "Empty body. Send the CSV with: curl --data-binary @data/stations.csv "
            "-H 'Content-Type: text/csv'",
        )
    try:
        return await run_in_threadpool(ingest_stations_csv, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@app.post("/ingest/quakes", tags=["ingest"], dependencies=[Depends(require_ingest_token)])
def ingest_events(
    start: date | None = None,
    end: date | None = None,
    min_magnitude: float = Query(4.0, ge=0, le=10),
) -> dict:
    start, end = resolve_window(start, end)
    return ingest_quakes(start, end, min_magnitude)


@app.get("/ingest/runs", tags=["ingest"])
def ingest_runs(limit: int = Query(10, ge=1, le=100)) -> dict:
    rows = db.fetch_all(
        "SELECT id, source, status, started_at, finished_at, rows_read, rows_written,"
        "       rows_skipped, params, error"
        "  FROM ingest_runs ORDER BY id DESC LIMIT %(limit)s",
        {"limit": limit},
    )
    return {"count": len(rows), "rows": rows}
