"""The analytical SQL, loaded from sql/*.sql.

Keeping each query in its own file means it can be read, reviewed and pasted
into psql without translation, which is the whole reason the project exists.
The tests assert on the same files the API runs.
"""

from functools import lru_cache
from pathlib import Path

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"

# name -> file, so a typo in the API layer fails at import time, not at request time.
QUERY_FILES = {
    "daily_activity": "daily_activity.sql",
    "top_events_per_region": "top_events_per_region.sql",
    "second_highest_per_region": "second_highest_per_region.sql",
    "station_activity": "station_activity.sql",
    "magnitude_percentiles": "magnitude_percentiles.sql",
    "activity_streaks": "activity_streaks.sql",
}


@lru_cache
def get_query(name: str) -> str:
    try:
        filename = QUERY_FILES[name]
    except KeyError:
        raise KeyError(f"Unknown query {name!r}; known: {', '.join(sorted(QUERY_FILES))}") from None
    return (SQL_DIR / filename).read_text()
