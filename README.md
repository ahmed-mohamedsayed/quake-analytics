# Quake analytics

A small service that ingests two sources into Postgres and answers analytical
questions about them with SQL: one CSV of seismic stations, and the public USGS
earthquake catalogue. The API is the delivery mechanism; the SQL is the work.

```
POST /ingest/stations   (CSV body)          -> 34 stations upserted
POST /ingest/quakes?start=&end=&min_magnitude=  -> 421 events upserted

GET /analytics/daily?start=2026-11-30&end=2026-12-13&min_magnitude=4.5
-> 14 days, including the quiet ones, with a 7-day rolling mean and day-over-day change
```

Real numbers from the bundled window: 421 events across 69 regions, 34 stations,
10 of which had nothing within 500 km.

## The two sources

**Stations (CSV, `data/stations.csv`).** Reference data maintained by hand: code,
name, country, region, coordinates, elevation, install date. Loaded by a
parse-and-upsert keyed on the station code, so a re-run is harmless and a fixed
typo is just another run. Bad rows are skipped and reported instead of aborting
the load.

**Earthquakes (USGS FDSN API, no key).**
`https://earthquake.usgs.gov/fdsnws/event/1/query?format=geojson&...` returns
GeoJSON features. The USGS event id is the natural key, so an overlapping re-run
updates rows rather than duplicating them, which matters because the catalogue
revises magnitudes and depths for days after an event. The full original feature
is kept in a `jsonb` column so nothing the schema does not model is lost.

## Schema

```
stations(id, code unique, name, country, region, lat, lon, elevation_m, installed_on, ...)
earthquakes(id, event_id unique, occurred_at, magnitude, depth_km, region,
            lat, lon, significance, alert, tsunami, review_status, network,
            payload jsonb, ingested_at)
ingest_runs(id, source, status, started_at, finished_at, rows_read, rows_written,
            rows_skipped, params jsonb, error)
```

`region` is derived at ingest time from the USGS `place` string by taking its
last comma-separated segment ("17 km W of Sarangani, Philippines" ->
"Philippines"). It is a documented heuristic, not a geocoder, and it is what the
per-region analytics group by.

`ingest_runs` exists so "why do the numbers look wrong" has an answer that
survives log retention: when the last load ran, over what window, and how many
rows it touched.

## The questions, and the SQL behind them

Each query is a file in `sql/`, parameterised and documented at the top. They
are also the queries the API runs, so what is written here is what is tested.

### 1. Daily activity with a 7-day trend — `sql/daily_activity.sql`

`GET /analytics/daily`

How many events per day, how strong, is the pace rising, and what is the weekly
trend? Three ideas do the work: `generate_series` produces a row for every day
including quiet ones (the "find the missing dates" question), a window frame
`ROWS BETWEEN 6 PRECEDING AND CURRENT ROW` gives the rolling mean over that
gap-free series, and `lag()` gives the day-over-day change. The first day's
change is NULL, which is the honest answer.

### 2. Top N events per region — `sql/top_events_per_region.sql`

`GET /analytics/top-events?n=3`

The "top N per group" question, answered in one pass with
`row_number() OVER (PARTITION BY region ORDER BY magnitude DESC)`. `row_number()`
returns exactly N rows per region even when magnitudes tie, with `occurred_at` as
a stable tie-break. `dense_rank()` would answer a different question ("the N
strongest magnitudes"). A `count(*) OVER (PARTITION BY region)` rides along so
the caller sees how much of the region the top three represent.

### 3. Second-strongest event per region — `sql/second_highest_per_region.sql`

`GET /analytics/second-highest`

The interview classic ("second highest salary per department"), in the form that
is actually correct: `dense_rank() = 2` gives the second *distinct* magnitude, so
two events tied at 6.1 are both first and the next distinct value is second.
`row_number() = 2` would hand back another 6.1, which reads as a bug. The subquery
per region and `OFFSET 1` alternatives are noted in the file header, with why
they were not used. `FILTER (WHERE rank = 2)` collapses back to one row per
region and returns NULL where there is no second value, which is the right answer.

### 4. Station activity within a radius — `sql/station_activity.sql`

`GET /analytics/stations?radius_km=500`

The join between the two sources, which share no key, so the join condition is
geography. `LEFT JOIN LATERAL` runs the aggregate once per station and keeps
every station, so a station with nothing nearby comes back with zero events
instead of disappearing (the "which stations recorded nothing" question, without
a second query). Distance is a plain-SQL haversine (`migrations/002_functions.sql`)
because PostGIS and the `earthdistance`/`cube` extensions are not guaranteed to
exist on a managed Postgres.

### 5. Percentiles by depth band — `sql/magnitude_percentiles.sql`

`GET /analytics/percentiles`

`avg()` hides the shape of a distribution, so this adds
`percentile_cont(0.5)` (median) and `percentile_cont(0.9)` per depth band, using
ordered-set aggregate syntax (`WITHIN GROUP (ORDER BY ...)`). The bands are the
standard seismological split at 70 km and 300 km, computed once in a CTE rather
than repeated in the `GROUP BY`.

### 6. Longest run of consecutive active days — `sql/activity_streaks.sql`

`GET /analytics/streaks?min_magnitude=4.5`

Gaps and islands: subtracting `row_number()` from a date gives a constant for
every consecutive run, so grouping on it produces one row per streak. The same
pattern answers "longest login streak" and "consecutive failed payments".

## API

| Method | Path | Notes |
| --- | --- | --- |
| GET | `/` | Endpoint index. |
| GET | `/health` | Database check plus the event count. |
| GET | `/analytics/daily` | `start`, `end`, `region`, `min_magnitude`. |
| GET | `/analytics/top-events` | `start`, `end`, `region`, `min_magnitude`, `n` (1-20). |
| GET | `/analytics/second-highest` | `start`, `end`, `region`. |
| GET | `/analytics/stations` | `start`, `end`, `radius_km`. |
| GET | `/analytics/percentiles` | `start`, `end`, `region`. |
| GET | `/analytics/streaks` | `start`, `end`, `min_magnitude`, `limit`. |
| POST | `/ingest/stations` | CSV as the request body. Needs `X-Ingest-Token`. |
| POST | `/ingest/quakes` | `start`, `end`, `min_magnitude`. Needs `X-Ingest-Token`. |
| GET | `/ingest/runs` | Recent ingest attempts. |

Defaults: the window is the last 30 days, `min_magnitude` is 0 for the analytics
endpoints (4.0 for ingest), radius is 500 km. Windows longer than 366 days, a
`start` after the `end`, and out-of-range parameters are rejected with 422.

Ingest over HTTP is disabled unless `INGEST_TOKEN` is set, and then only accepts
a matching `X-Ingest-Token` header. A public deployment therefore cannot be made
to hammer the USGS API by a stranger, while the CLI keeps working for cron.

Every analytical response uses the same envelope:

```json
{"window": {"start": "2026-11-30", "end": "2026-12-13"},
 "filters": {"min_magnitude": 4.5},
 "count": 14,
 "rows": [{"day": "2026-11-30", "events": 40, "max_magnitude": "7.4",
           "events_7day_avg": "40.00", "change_vs_previous_day": null}]}
```

## Running it

Docker:

```bash
docker compose up --build              # db + api on :8000, migrations applied
docker compose --profile tools run --rm loader   # stations CSV + last 14 days
curl -s localhost:8000/analytics/second-highest | head -c 400
```

Local:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                   # point DATABASE_URL at your Postgres
python -m app.migrate
python -m app.cli stations --file data/stations.csv
python -m app.cli quakes --days 14 --min-magnitude 4.0
uvicorn app.main:app --reload
```

CLI commands, all of which print their summary as JSON:

```
python -m app.migrate                       apply pending SQL migrations
python -m app.cli stations --file FILE      load stations from CSV
python -m app.cli quakes --days N           pull the last N days from USGS
python -m app.cli quakes --start --end      explicit window
python -m app.cli runs --limit 10           recent ingest attempts
```

## Tests

```bash
pytest
```

63 tests against a real Postgres database (created on demand, truncated between
tests):

- migrations: recorded once, re-running applies nothing, tables exist,
  `distance_km` matches known great-circle distances, impossible coordinates are
  rejected by a check constraint;
- stations ingest: parsing, missing columns, rejected rows, idempotent upsert,
  updates to changed values, run accounting including skipped rows;
- quakes ingest: region derivation from real place strings, feature mapping,
  unusable features skipped, idempotent upsert that applies revisions, request
  parameters, and a failed fetch recorded as a failed run with no rows written;
- analytics: every query against a hand-built dataset with worked-out answers,
  including the quiet-day zero fill, the rolling mean, the `dense_rank` tie
  behaviour, the station anti-join, the percentiles, and the streak islands;
- API: envelope shape, default window, window and parameter validation, ingest
  token rules (missing, wrong, disabled), CSV upload success and failure, and the
  run listing.

`scripts/verify_api.sh` walks the running service with curl: every analytics
endpoint, ingest with no token and a wrong token (both 401), an idempotent CSV
reload (inserted 0, updated 34), a live USGS ingest, and the audit trail.

## Layout

```
app/
  api.py          FastAPI routes
  cli.py          cron-friendly entry points
  config.py       settings from the environment
  db.py           connection pool and query helpers
  migrate.py      forward-only migration runner
  queries.py      maps a query name to its sql/ file
  ingest/
    stations.py   CSV parse, validate, upsert
    quakes.py     USGS fetch, map, upsert
    runs.py       the ingest_runs audit row
migrations/       schema and the haversine function
sql/              one documented query per analytical question
tests/            pytest suite plus a trimmed real USGS response
scripts/          curl smoke test
data/             stations.csv
```

## Tradeoffs and what is next

- **Distance without PostGIS.** The haversine is exact enough for a catalogue at
  magnitude 4 and needs no extension, but it cannot use an index. At scale the
  answer is PostGIS `geography` with a GiST index, or a bounding-box prefilter on
  latitude/longitude before the exact distance.
- **Single page from USGS.** The ingest asks for one page of up to 20,000
  features and reports `truncated: true` when the window is bigger than that.
  Paging with `offset` is the next step for wide historical loads.
- **Region from `place`.** Cheap, deterministic, and wrong at the edges (a
  quake "off the coast of Oregon" is its own region). A reverse geocode or a
  polygon lookup would fix it, at the cost of a dependency.
- **No scheduler in the service.** Cron or a compose `loader` run drives ingest;
  the service stays stateless and can scale horizontally.
- **No auth on the analytics endpoints.** They are read-only and public by
  design here; in a product they would sit behind the same gateway as the rest.

## بالعربي

خدمة صغيرة بتدخّل بيانات محطات رصد الزلازل من ملف CSV، وبيانات الزلازل من USGS، في Postgres. بعد كده بتجاوب على أسئلة تحليلية بـ SQL: متوسط متحرك لسبعة أيام، أقوى زلزال في كل منطقة، تاني أقوى زلزال، أطول سلسلة أيام متتالية فيها نشاط، والنسب المئوية حسب العمق.

التشغيل:

```bash
cp .env.example .env
docker compose up --build
docker compose --profile tools run --rm loader
```

الاختبارات بـ `pytest`.
