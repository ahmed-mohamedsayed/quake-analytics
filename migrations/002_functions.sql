-- Haversine distance between two points, in kilometres.
--
-- The station queries need "which events happened near this sensor". PostGIS
-- would be the answer at scale, and the earthdistance/cube extensions would
-- cover the common case, but neither is guaranteed to exist on a managed
-- Postgres. Plain SQL is: 6371 km is the mean Earth radius, and the formula is
-- the great-circle distance on a sphere, accurate to about 0.5% which is far
-- below the precision of a magnitude-4 catalogue.
--
-- Marked IMMUTABLE so the planner can fold it and so it can be indexed later
-- (see the note in docs/SQL.md about the expression index that would be the
-- next step).

CREATE OR REPLACE FUNCTION distance_km(
    lat1 double precision,
    lon1 double precision,
    lat2 double precision,
    lon2 double precision
) RETURNS double precision
LANGUAGE sql
IMMUTABLE
PARALLEL SAFE
AS $$
    SELECT 6371.0088 * 2 * asin(sqrt(
        power(sin(radians(lat2 - lat1) / 2), 2)
        + cos(radians(lat1)) * cos(radians(lat2))
          * power(sin(radians(lon2 - lon1) / 2), 2)
    ));
$$;
