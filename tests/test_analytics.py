"""The analytics queries, checked against a dataset whose answers were worked
out by hand (see the comment block in conftest.py).

Every test here runs the same SQL file the API serves, so a change to a query
that breaks its meaning fails here before it reaches a client.
"""

from datetime import date

import pytest

from app import db
from app.queries import get_query

pytestmark = pytest.mark.usefixtures("dataset")

START = date(2026, 1, 1)
END = date(2026, 1, 10)


def run(name: str, **params):
    return db.fetch_all(get_query(name), {"start": START, "end": END, **params})


# --- daily activity ---------------------------------------------------------


def test_daily_activity_fills_quiet_days_with_zero():
    rows = run("daily_activity", region=None, min_magnitude=0)

    assert len(rows) == 10
    assert [row["events"] for row in rows] == [1, 1, 1, 1, 1, 1, 0, 1, 0, 0]
    quiet = rows[6]
    assert quiet["day"] == date(2026, 1, 7)
    assert quiet["max_magnitude"] is None
    assert quiet["avg_magnitude"] is None


def test_daily_activity_rolling_average_and_change():
    rows = run("daily_activity", region=None, min_magnitude=0)
    by_day = {row["day"]: row for row in rows}

    assert float(by_day[date(2026, 1, 1)]["events_7day_avg"]) == 1.0
    assert by_day[date(2026, 1, 1)]["change_vs_previous_day"] is None
    assert by_day[date(2026, 1, 2)]["change_vs_previous_day"] == 0
    # 6 events over the 7 days up to 8 January
    assert float(by_day[date(2026, 1, 8)]["events_7day_avg"]) == pytest.approx(0.86)
    assert by_day[date(2026, 1, 8)]["change_vs_previous_day"] == 1
    assert by_day[date(2026, 1, 7)]["change_vs_previous_day"] == -1


def test_daily_activity_respects_the_region_filter():
    rows = run("daily_activity", region="Beta", min_magnitude=0)

    assert len(rows) == 10
    assert sum(row["events"] for row in rows) == 2
    assert [row["events"] for row in rows if row["events"]] == [1, 1]


def test_daily_activity_respects_the_magnitude_threshold():
    rows = run("daily_activity", region=None, min_magnitude=5.0)

    assert sum(row["events"] for row in rows) == 4  # 5.0, 6.0, 6.0, 5.5


def test_daily_activity_on_an_empty_window_is_all_zeros():
    rows = db.fetch_all(
        get_query("daily_activity"),
        {
            "start": date(2025, 1, 1),
            "end": date(2025, 1, 3),
            "region": None,
            "min_magnitude": 0,
        },
    )

    assert len(rows) == 3
    assert all(row["events"] == 0 for row in rows)


# --- top N per region -------------------------------------------------------


def test_top_events_per_region_returns_n_rows_per_region():
    rows = run("top_events_per_region", region=None, min_magnitude=0, n=2)

    assert len(rows) == 4
    alpha = [row for row in rows if row["region"] == "Alpha"]
    beta = [row for row in rows if row["region"] == "Beta"]

    assert [row["rank_in_region"] for row in alpha] == [1, 2]
    # Both are 6.0; the earlier event wins the tie-break.
    assert [row["event_id"] for row in alpha] == ["ev-a2", "ev-a4"]
    assert alpha[0]["region_events"] == 5
    assert [row["event_id"] for row in beta] == ["ev-b2", "ev-b1"]


def test_top_events_can_be_narrowed_to_one_region():
    rows = run("top_events_per_region", region="Beta", min_magnitude=0, n=5)

    assert [row["event_id"] for row in rows] == ["ev-b2", "ev-b1"]


# --- second highest ---------------------------------------------------------


def test_second_highest_uses_distinct_magnitudes():
    rows = run("second_highest_per_region", region=None)
    by_region = {row["region"]: row for row in rows}

    alpha = by_region["Alpha"]
    assert float(alpha["highest_magnitude"]) == 6.0
    # 5.0, not the second 6.0: dense_rank answers "second distinct strength".
    assert float(alpha["second_highest_magnitude"]) == 5.0
    assert alpha["events_at_the_top"] == 2
    assert alpha["events_considered"] == 5

    beta = by_region["Beta"]
    assert float(beta["highest_magnitude"]) == 5.5
    assert float(beta["second_highest_magnitude"]) == 4.5
    assert beta["events_at_the_top"] == 1


def test_second_highest_is_null_when_a_region_has_one_magnitude():
    with db.connection() as conn:
        conn.execute(
            "INSERT INTO earthquakes (event_id, occurred_at, magnitude, latitude,"
            " longitude, region, payload)"
            " VALUES ('ev-c1', '2026-01-09 00:00+00', 4.2, 1, 1, 'Gamma', '{}'::jsonb)"
        )

    rows = run("second_highest_per_region", region="Gamma")

    assert float(rows[0]["highest_magnitude"]) == 4.2
    assert rows[0]["second_highest_magnitude"] is None


# --- station activity -------------------------------------------------------


def test_station_activity_joins_events_by_distance():
    rows = run("station_activity", radius_km=500)
    by_code = {row["code"]: row for row in rows}

    assert by_code["ALPH"]["events"] == 5
    assert float(by_code["ALPH"]["max_magnitude"]) == 6.0
    assert float(by_code["ALPH"]["closest_km"]) == 0.0
    assert by_code["BETA"]["events"] == 2
    assert float(by_code["BETA"]["max_magnitude"]) == 5.5


def test_station_activity_keeps_quiet_stations():
    rows = run("station_activity", radius_km=500)
    quiet = {row["code"]: row for row in rows}["QUIT"]

    assert quiet["events"] == 0
    assert quiet["max_magnitude"] is None
    assert quiet["closest_km"] is None


def test_station_activity_radius_shrinks_the_catchment():
    wide = {row["code"]: row["events"] for row in run("station_activity", radius_km=500)}
    narrow = {row["code"]: row["events"] for row in run("station_activity", radius_km=50)}

    assert wide["ALPH"] == 5
    assert narrow["ALPH"] == 3  # the ~99 km and ~400 km events drop out
    assert wide["BETA"] == 2
    assert narrow["BETA"] == 1


# --- percentiles ------------------------------------------------------------


def test_percentiles_per_depth_band():
    rows = run("magnitude_percentiles", region=None)
    by_band = {row["depth_band"]: row for row in rows}

    shallow = by_band["shallow (<70 km)"]
    assert shallow["events"] == 4
    assert float(shallow["avg_magnitude"]) == pytest.approx(4.63)
    assert float(shallow["median_magnitude"]) == pytest.approx(4.75)
    assert float(shallow["p90_magnitude"]) == pytest.approx(5.70)

    intermediate = by_band["intermediate (70-300 km)"]
    assert intermediate["events"] == 2
    assert float(intermediate["median_magnitude"]) == pytest.approx(5.75)
    assert float(intermediate["p90_magnitude"]) == pytest.approx(5.95)

    deep = by_band["deep (>=300 km)"]
    assert deep["events"] == 1
    assert float(deep["median_magnitude"]) == pytest.approx(4.0)


# --- streaks ----------------------------------------------------------------


def test_streaks_find_the_longest_consecutive_runs():
    rows = run("activity_streaks", min_magnitude=4.0, limit=5)

    assert len(rows) == 2
    assert rows[0]["streak_start"] == date(2026, 1, 1)
    assert rows[0]["streak_end"] == date(2026, 1, 5)
    assert rows[0]["length_days"] == 5
    assert rows[1]["length_days"] == 1
    assert rows[1]["streak_start"] == date(2026, 1, 8)


def test_streaks_threshold_changes_the_islands():
    # With a 5.5 threshold only 2, 5 and 8 January qualify: no run longer than 1.
    rows = run("activity_streaks", min_magnitude=5.5, limit=5)

    assert [row["length_days"] for row in rows] == [1, 1, 1]
