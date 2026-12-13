"""Ingest audit trail.

Every ingest writes one row to ingest_runs and updates it when it finishes, so
"the numbers look wrong" has an answer that does not depend on log retention:
when did the last load run, over what window, and how many rows did it touch.
"""

from contextlib import contextmanager
from typing import Any, Iterator

from psycopg.types.json import Json

from app import db


@contextmanager
def ingest_run(source: str, params: dict[str, Any]) -> Iterator[dict[str, int]]:
    stats = {"rows_read": 0, "rows_written": 0, "rows_skipped": 0}

    with db.connection() as conn:
        row = conn.execute(
            "INSERT INTO ingest_runs (source, status, params)"
            " VALUES (%s, 'running', %s) RETURNING id",
            (source, Json(params)),
        ).fetchone()
        run_id = row["id"]

    try:
        yield stats
    except Exception as exc:
        _finish(run_id, "failed", stats, str(exc)[:2000])
        raise
    else:
        _finish(run_id, "succeeded", stats, None)


def _finish(run_id: int, status: str, stats: dict[str, int], error: str | None) -> None:
    with db.connection() as conn:
        conn.execute(
            "UPDATE ingest_runs"
            "   SET status = %s, finished_at = now(), rows_read = %s,"
            "       rows_written = %s, rows_skipped = %s, error = %s"
            " WHERE id = %s",
            (
                status,
                stats["rows_read"],
                stats["rows_written"],
                stats["rows_skipped"],
                error,
                run_id,
            ),
        )
