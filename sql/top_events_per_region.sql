-- Question: what were the three strongest events in each region?
--
-- This is the classic "top N per group" question. Three ways to answer it:
--   * a correlated subquery per region - O(regions) scans, hard to extend;
--   * LATERAL + LIMIT per region - also O(regions) scans, but readable;
--   * a window function over one pass - what is used here.
--
-- row_number() gives exactly N rows per region even when magnitudes tie.
-- dense_rank() would give N distinct magnitude levels instead, which is a
-- different question ("the three strongest magnitudes"). Keeping the tie-break
-- on occurred_at makes the result stable across runs.
--
-- The count(*) OVER (PARTITION BY region) rides along so the caller can see how
-- much of the region the top three represent, without a second query.
--
-- Parameters: start, end (inclusive), region (nullable), min magnitude, n.

WITH ranked AS (
    SELECT region,
           event_id,
           place,
           occurred_at,
           magnitude,
           depth_km,
           row_number() OVER (
               PARTITION BY region
               ORDER BY magnitude DESC NULLS LAST, occurred_at
           ) AS rank_in_region,
           count(*) OVER (PARTITION BY region) AS region_events
      FROM earthquakes
     WHERE occurred_at >= %(start)s::date
       AND occurred_at <  (%(end)s::date + 1)
       AND magnitude >= %(min_magnitude)s
       AND (%(region)s::text IS NULL OR region = %(region)s::text)
)
SELECT region,
       rank_in_region,
       event_id,
       place,
       occurred_at,
       magnitude,
       depth_km,
       region_events
  FROM ranked
 WHERE rank_in_region <= %(n)s
 ORDER BY region, rank_in_region;
