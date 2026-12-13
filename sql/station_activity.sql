-- Question: how active was the ground near each station in the window?
--
-- This is the query that joins the two sources the service ingests: the CSV
-- reference table (stations) and the API event table (earthquakes). They share
-- no key, so the join condition is geography.
--
-- LEFT JOIN LATERAL runs the aggregate once per station and keeps every station
-- in the output. A station with nothing inside the radius still appears, with
-- zero events and NULL distances, which is how the "stations with no activity"
-- question gets answered without a second query or a NOT EXISTS subquery.
--
-- distance_km() is the plain-SQL haversine from migrations/002_functions.sql.
-- It is computed twice (once for the filter, once for the minimum) because the
-- filter has to run before the aggregate; wrapping the whole thing in a CTE
-- would materialise every pair, which is worse.
--
-- Parameters: start, end (inclusive), radius in km.

SELECT station.code,
       station.name,
       station.country,
       station.region,
       station.latitude,
       station.longitude,
       nearby.events,
       nearby.max_magnitude,
       nearby.last_event_at,
       nearby.closest_km
  FROM stations AS station
  LEFT JOIN LATERAL (
      SELECT count(*)                     AS events,
             max(event.magnitude)         AS max_magnitude,
             max(event.occurred_at)       AS last_event_at,
             round(min(distance_km(station.latitude, station.longitude,
                                   event.latitude, event.longitude))::numeric, 1)
                                          AS closest_km
        FROM earthquakes AS event
       WHERE event.occurred_at >= %(start)s::date
         AND event.occurred_at <  (%(end)s::date + 1)
         AND distance_km(station.latitude, station.longitude,
                         event.latitude, event.longitude) <= %(radius_km)s
  ) AS nearby ON true
 ORDER BY nearby.events DESC, station.code;
