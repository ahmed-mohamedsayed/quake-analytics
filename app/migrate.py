"""A very small forward-only migration runner.

Every file in migrations/ is applied once, in filename order, and recorded in
schema_migrations. Each file runs inside its own transaction, so a failure
leaves the database exactly as it was before that file.

The files are written to be re-runnable (IF NOT EXISTS, CREATE OR REPLACE), but
the recorded name is what actually prevents a second run.
"""

from pathlib import Path

import psycopg

from app.config import get_settings

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"

BOOTSTRAP = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    name       text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
)
"""


def apply_migrations(conninfo: str | None = None) -> list[str]:
    """Apply every pending migration. Returns the names that were applied."""
    dsn = conninfo or get_settings().database_url
    applied: list[str] = []

    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(BOOTSTRAP)
        already = {row[0] for row in conn.execute("SELECT name FROM schema_migrations").fetchall()}

        for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
            if path.name in already:
                continue
            with conn.transaction():
                conn.execute(path.read_text())
                conn.execute("INSERT INTO schema_migrations (name) VALUES (%s)", (path.name,))
            applied.append(path.name)

    return applied


if __name__ == "__main__":  # python -m app.migrate
    names = apply_migrations()
    print(f"applied {len(names)} migration(s): {', '.join(names) or 'none'}")
