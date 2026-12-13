"""Ingest pipelines, one per source."""

from app.ingest.quakes import ingest_quakes
from app.ingest.stations import ingest_stations_csv

__all__ = ["ingest_quakes", "ingest_stations_csv"]
