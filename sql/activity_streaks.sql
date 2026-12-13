-- Question: what was the longest run of consecutive days with at least one
-- event above the magnitude threshold?
--
-- This is the "gaps and islands" pattern. The trick is that subtracting a
-- row_number() from a date produces a constant for every consecutive run:
--
--   day          row_number   day - row_number
--   2026-11-01   1            2026-10-31
--   2026-11-02   2            2026-10-31   <- same value, same island
--   2026-11-05   3            2026-11-02   <- new value, new island
--
-- Grouping on that constant gives one row per run. The same pattern answers
-- "longest streak of logins", "consecutive failed payments" and "sessions"
-- (with timestamps instead of dates, using lag() and a > 30 minute rule).
--
-- Parameters: start, end (inclusive), min magnitude, row limit.

WITH active_days AS (
    SELECT DISTINCT (occurred_at AT TIME ZONE 'UTC')::date AS day
      FROM earthquakes
     WHERE occurred_at >= %(start)s::date
       AND occurred_at <  (%(end)s::date + 1)
       AND magnitude >= %(min_magnitude)s
),
islands AS (
    SELECT day,
           day - (row_number() OVER (ORDER BY day))::int AS island_id
      FROM active_days
)
SELECT min(day)   AS streak_start,
       max(day)   AS streak_end,
       count(*)::int AS length_days
  FROM islands
 GROUP BY island_id
 ORDER BY length_days DESC, streak_start
 LIMIT %(limit)s;
