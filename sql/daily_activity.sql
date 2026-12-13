-- Question: for each day in the window, how many events were recorded, how
-- strong were they, is the pace rising or falling, and what is the 7-day trend?
--
-- Three things make this more than a GROUP BY:
--   1. generate_series produces a row for every day, including days with no
--      events. Without it the answer silently skips quiet days, which is exactly
--      the shape of a "find the missing dates" interview question.
--   2. A window frame (ROWS BETWEEN 6 PRECEDING AND CURRENT ROW) computes a
--      rolling 7-day mean over that gap-free series.
--   3. lag() compares each day with the one before it.
--
-- Parameters: start date, end date (inclusive), region (nullable), min magnitude.

WITH span AS (
    SELECT generate_series(
               %(start)s::date,
               %(end)s::date,
               interval '1 day'
           )::date AS day
),
per_day AS (
    SELECT (occurred_at AT TIME ZONE 'UTC')::date AS day,
           count(*)                              AS events,
           max(magnitude)                        AS max_magnitude,
           round(avg(magnitude), 2)              AS avg_magnitude
      FROM earthquakes
     WHERE occurred_at >= %(start)s::date
       AND occurred_at <  (%(end)s::date + 1)
       AND magnitude >= %(min_magnitude)s
       AND (%(region)s::text IS NULL OR region = %(region)s::text)
     GROUP BY 1
)
SELECT span.day,
       coalesce(per_day.events, 0)                       AS events,
       per_day.max_magnitude,
       per_day.avg_magnitude,
       round(avg(coalesce(per_day.events, 0)) OVER (
             ORDER BY span.day
             ROWS BETWEEN 6 PRECEDING AND CURRENT ROW), 2) AS events_7day_avg,
       coalesce(per_day.events, 0)
         - lag(coalesce(per_day.events, 0)) OVER (ORDER BY span.day) AS change_vs_previous_day
  FROM span
  LEFT JOIN per_day USING (day)
 ORDER BY span.day;
