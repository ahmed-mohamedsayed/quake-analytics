-- Question: what was the second-strongest event in each region?
--
-- The interview classic, in its honest form. "Second highest salary per
-- department" is usually answered three ways:
--
--   SELECT max(magnitude) FROM earthquakes
--    WHERE region = r AND magnitude < (SELECT max(magnitude) ...)   -- subquery per region
--
--   ORDER BY magnitude DESC OFFSET 1 LIMIT 1                       -- one region at a time
--
--   dense_rank() = 2                                               -- one pass, all regions
--
-- dense_rank() is used here because it answers the question people actually
-- mean: the second *distinct* strength. Two events tied at magnitude 6.1 are
-- both first, and the next distinct value is second. row_number() = 2 would
-- hand back a 6.1 tie instead, which reads as a bug to anyone looking at the
-- output.
--
-- FILTER (WHERE rank = 2) collapses the ranked rows back to one row per region
-- and returns NULL for regions that only ever had one magnitude, which is the
-- correct answer to "second highest" when there is no second value.
--
-- Parameters: start, end (inclusive), region (nullable).

WITH ranked AS (
    SELECT region,
           magnitude,
           dense_rank() OVER (
               PARTITION BY region ORDER BY magnitude DESC
           ) AS magnitude_rank
      FROM earthquakes
     WHERE occurred_at >= %(start)s::date
       AND occurred_at <  (%(end)s::date + 1)
       AND magnitude IS NOT NULL
       AND (%(region)s::text IS NULL OR region = %(region)s::text)
)
SELECT region,
       max(magnitude) FILTER (WHERE magnitude_rank = 1) AS highest_magnitude,
       max(magnitude) FILTER (WHERE magnitude_rank = 2) AS second_highest_magnitude,
       count(*)       FILTER (WHERE magnitude_rank = 1) AS events_at_the_top,
       count(*)                                         AS events_considered
  FROM ranked
 GROUP BY region
 ORDER BY second_highest_magnitude DESC NULLS LAST, region;
