"""Command line entry point: the cron-friendly side of the same service.

    python -m app.cli migrate
    python -m app.cli stations --file data/stations.csv
    python -m app.cli quakes --days 14 --min-magnitude 4.0
    python -m app.cli runs --limit 5
"""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from app import db
from app.ingest.quakes import ingest_quakes
from app.ingest.stations import ingest_stations_csv
from app.migrate import apply_migrations


def _parse_date(value: str) -> date:
    return date.fromisoformat(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="quake-analytics", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("migrate", help="apply pending SQL migrations")

    stations = sub.add_parser("stations", help="load a stations CSV")
    stations.add_argument("--file", default="data/stations.csv", type=Path)

    quakes = sub.add_parser("quakes", help="ingest a window from the USGS API")
    quakes.add_argument("--start", type=_parse_date)
    quakes.add_argument("--end", type=_parse_date)
    quakes.add_argument("--days", type=int, default=14)
    quakes.add_argument("--min-magnitude", type=float, default=4.0)

    runs = sub.add_parser("runs", help="show recent ingest runs")
    runs.add_argument("--limit", type=int, default=10)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.command == "migrate":
        applied = apply_migrations()
        print(json.dumps({"applied": applied}, indent=2))

    elif args.command == "stations":
        summary = ingest_stations_csv(args.file.read_text())
        print(json.dumps(summary, indent=2, default=str))

    elif args.command == "quakes":
        end = args.end or date.today()
        start = args.start or end - timedelta(days=args.days - 1)
        summary = ingest_quakes(start, end, args.min_magnitude)
        print(json.dumps(summary, indent=2, default=str))

    elif args.command == "runs":
        rows = db.fetch_all(
            "SELECT id, source, status, started_at, rows_read, rows_written, rows_skipped"
            "  FROM ingest_runs ORDER BY id DESC LIMIT %(limit)s",
            {"limit": args.limit},
        )
        print(json.dumps(rows, indent=2, default=str))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
