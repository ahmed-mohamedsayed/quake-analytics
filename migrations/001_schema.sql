-- Core schema for the seismic activity warehouse.
--
-- Three tables, each with one job:
--   stations      reference data loaded from a CSV (one row per sensor)
--   earthquakes   event data loaded from the USGS public API (one row per event)
--   ingest_runs   an audit row per ingest attempt, so a silent failure is visible
--
-- The original USGS feature is kept in payload so any field this schema does not
-- model can still be recovered without a re-ingest.

CREATE TABLE IF NOT EXISTS stations (
    id           bigserial PRIMARY KEY,
    code         text NOT NULL UNIQUE,
    name         text NOT NULL,
    country      text NOT NULL,
    region       text NOT NULL,
    latitude     double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude    double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    elevation_m  integer NOT NULL DEFAULT 0,
    installed_on date,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS earthquakes (
    id             bigserial PRIMARY KEY,
    event_id       text NOT NULL UNIQUE,
    occurred_at    timestamptz NOT NULL,
    updated_at     timestamptz,
    magnitude      numeric(3,1),
    magnitude_type text,
    place          text,
    region         text NOT NULL DEFAULT 'Unknown',
    latitude       double precision NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude      double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    depth_km       numeric(7,2),
    significance   integer,
    alert          text,
    tsunami        boolean NOT NULL DEFAULT false,
    review_status  text,
    network        text,
    payload        jsonb NOT NULL,
    ingested_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS earthquakes_occurred_at_idx ON earthquakes (occurred_at DESC);
CREATE INDEX IF NOT EXISTS earthquakes_region_time_idx ON earthquakes (region, occurred_at DESC);
CREATE INDEX IF NOT EXISTS earthquakes_magnitude_idx ON earthquakes (magnitude DESC);

CREATE TABLE IF NOT EXISTS ingest_runs (
    id           bigserial PRIMARY KEY,
    source       text NOT NULL,
    status       text NOT NULL,
    started_at   timestamptz NOT NULL DEFAULT now(),
    finished_at  timestamptz,
    rows_read    integer NOT NULL DEFAULT 0,
    rows_written integer NOT NULL DEFAULT 0,
    rows_skipped integer NOT NULL DEFAULT 0,
    params       jsonb NOT NULL DEFAULT '{}'::jsonb,
    error        text
);

CREATE INDEX IF NOT EXISTS ingest_runs_started_at_idx ON ingest_runs (started_at DESC);
