-- Question: how strong are events at each depth band - typical strength, and
-- the strength only the strongest tenth reach?
--
-- Depth bands are the standard seismological split: shallow (<70 km),
-- intermediate (70-300 km) and deep (>=300 km), because deep events release
-- energy differently and shake the surface less.
--
-- avg() alone hides the shape of the distribution, so percentile_cont() adds
-- the median and the 90th percentile. percentile_cont interpolates between
-- values (what "the median magnitude" usually means); percentile_disc returns
-- an actual observed value. Both are ordered-set aggregates, so they take the
-- WITHIN GROUP (ORDER BY ...) form rather than a plain function argument.
--
-- The CASE bucket is computed in a CTE instead of the GROUP BY so the same
-- expression is not written twice and the plan stays readable.
--
-- Parameters: start, end (inclusive), region (nullable).

WITH banded AS (
    SELECT region,
           magnitude,
           CASE
               WHEN depth_km IS NULL THEN 'unknown'
               WHEN depth_km < 70   THEN 'shallow (<70 km)'
               WHEN depth_km < 300  THEN 'intermediate (70-300 km)'
               ELSE                      'deep (>=300 km)'
           END AS depth_band
      FROM earthquakes
     WHERE occurred_at >= %(start)s::date
       AND occurred_at <  (%(end)s::date + 1)
       AND magnitude IS NOT NULL
       AND (%(region)s::text IS NULL OR region = %(region)s::text)
)
SELECT depth_band,
       count(*)                                        AS events,
       round(avg(magnitude), 2)                        AS avg_magnitude,
       round(percentile_cont(0.5) WITHIN GROUP (ORDER BY magnitude)::numeric, 2)
                                                       AS median_magnitude,
       round(percentile_cont(0.9) WITHIN GROUP (ORDER BY magnitude)::numeric, 2)
                                                       AS p90_magnitude
  FROM banded
 GROUP BY depth_band
 ORDER BY events DESC;
