from datetime import date

import pytest

from hyprposture.history import (
    Day,
    History,
    aggregate,
    duration,
    hours_table,
    period_of,
    run_length,
    since,
    summary,
    table,
    timeline,
)

MON, TUE = date(2026, 12, 21), date(2026, 12, 22)


def feed(history, state, seconds, start, day=MON, step=0.2):
    t = start
    for _ in range(round(seconds / step)):
        t += step
        history.record(state, t, day)
    return t


def test_time_goes_to_the_state_that_was_current(tmp_path):
    h = History(tmp_path / "h.json")
    t = feed(h, "good", 60, 0)
    t = feed(h, "slouching", 20, t)
    feed(h, "good", 20, t)
    day = h.today(MON)
    assert day.watched == pytest.approx(100, abs=0.5)
    assert day.slouching == pytest.approx(20, abs=0.5)
    assert day.slouches == 1
    assert day.upright == pytest.approx(0.8, abs=0.01)


def test_away_paused_and_gaps_are_not_counted(tmp_path):
    h = History(tmp_path / "h.json")
    t = feed(h, "good", 10, 0)
    t = feed(h, "away", 100, t, step=1.0)
    t = feed(h, "paused", 50, t)
    h.record("good", t + 3600, MON)  # woke from suspend
    feed(h, "good", 10, t + 3600)
    assert h.today(MON).watched == pytest.approx(20, abs=1.5)


def test_each_return_to_slouching_counts_once(tmp_path):
    h = History(tmp_path / "h.json")
    t = 0
    for _ in range(3):
        t = feed(h, "slouching", 5, t)
        t = feed(h, "good", 5, t)
    assert h.today(MON).slouches == 3


def test_days_are_separate_and_survive_a_restart(tmp_path):
    h = History(tmp_path / "state" / "h.json")
    t = feed(h, "good", 30, 0, MON)
    feed(h, "slouching", 30, t, TUE)
    h.save()
    again = History(h.path)
    assert again.today(MON).watched == pytest.approx(30, abs=0.5)
    assert again.today(TUE).slouches == 1
    assert list(again.as_dict()) == ["2026-12-21", "2026-12-22"]


def test_old_days_are_dropped_and_a_corrupt_file_is_ignored(tmp_path):
    h = History(tmp_path / "h.json")
    start = date(2010, 1, 1).toordinal()
    h.days = {date.fromordinal(start + n).isoformat(): Day(1, 0, 0) for n in range(4000)}
    h.save()
    kept = History(h.path).days
    assert len(kept) == 3660 and min(kept) > "2010-01-01"
    for junk in ("{not json", "[]", "null", '"text"'):
        h.path.write_text(junk)
        assert History(h.path).days == {}


def test_a_damaged_day_does_not_lose_the_others(tmp_path):
    path = tmp_path / "h.json"
    path.write_text(
        '{"2026-12-20": {"watched": 60, "slouching": 6, "slouches": 1, "extra": true},'
        ' "2026-12-21": {"watched": "oops"}, "2026-12-22": 5}'
    )
    assert History(path).days == {"2026-12-20": Day(60.0, 6.0, 1)}


def test_history_written_before_causes_were_tracked_still_loads(tmp_path):
    path = tmp_path / "h.json"
    path.write_text('{"2026-12-20": {"watched": 60, "slouching": 6, "slouches": 2}}')
    day = History(path).days["2026-12-20"]
    assert (day.slouches, day.neck, day.lean, day.tilt) == (2, 0, 0, 0)
    assert day.main_cause is None


def test_causes_are_counted_per_slouch(tmp_path):
    h = History(tmp_path / "h.json")
    t = 0
    for cause in ("neck", "tilt", "neck"):
        h.record("slouching", t := t + 0.2, MON, cause)
        h.record("slouching", t := t + 0.2, MON, "lean")  # changing mid-slouch is not a new one
        h.record("good", t := t + 0.2, MON)
    day = h.today(MON)
    assert (day.slouches, day.neck, day.lean, day.tilt) == (3, 2, 0, 1)
    assert day.main_cause == "neck"


def test_periods():
    assert period_of(date(2026, 12, 22), "day") == "2026-12-22"
    assert period_of(date(2026, 12, 22), "week") == "2026-W52"
    assert period_of(date(2027, 1, 1), "week") == "2026-W53"  # ISO week of the Thursday
    assert period_of(date(2026, 12, 22), "month") == "2026-12"
    assert period_of(date(2026, 12, 22), "year") == "2026"


def test_aggregate_sums_days_into_periods_oldest_first():
    days = {
        "2026-12-21": {"watched": 3600, "slouching": 360, "slouches": 4, "neck": 3, "tilt": 1},
        "2026-11-30": {"watched": 3600, "slouching": 1080, "slouches": 6, "lean": 6},
        "2026-12-22": {"watched": 7200, "slouching": 720, "slouches": 2, "neck": 2},
    }
    months = aggregate(days, "month")
    assert list(months) == ["2026-11", "2026-12"]
    december = months["2026-12"]
    assert (december.watched, december.slouches, december.neck) == (10800, 6, 5)
    assert december.upright == pytest.approx(0.9)
    assert december.slouches_per_hour == pytest.approx(2.0)
    assert december.main_cause == "neck"
    assert list(aggregate(days, "week")) == ["2026-W49", "2026-W52"]
    assert aggregate(days, "year")["2026"].watched == 14400
    assert len(aggregate(days, "day")) == 3


def test_wording():
    assert summary(Day()) == "Today: nothing recorded yet"
    assert summary(Day(12000, 720, 1)) == "Today: 94% upright over 3 h 20 min, 1 slouch"
    assert duration(59 * 60) == "59 min" and duration(3600) == "1 h 00 min"
    days = {"2026-12-21": {"watched": 7200, "slouching": 720, "slouches": 4, "lean": 4}}
    text = table(days)
    assert "2026-12-21" in text and "2 h 00 min" in text and "90%" in text
    assert "2.0" in text and "leaning in" in text
    assert "2026-12 " in table(days, by="month")
    assert table({}) == "No history yet."


def test_timeline_has_no_gaps_and_ends_today():
    days = {
        "2026-12-22": {"watched": 600, "slouching": 60, "slouches": 1},
        "2026-12-19": {"watched": 300, "slouching": 0, "slouches": 0},
        "2026-10-05": {"watched": 900, "slouching": 90, "slouches": 3},
    }
    by_day = timeline(days, "day", 5, TUE)
    assert [start.day for start, _ in by_day] == [18, 19, 20, 21, 22]
    assert [day.watched if day else None for _, day in by_day] == [None, 300, None, None, 600]

    by_week = timeline(days, "week", 2, TUE)
    assert [start.isoformat() for start, _ in by_week] == ["2026-12-14", "2026-12-21"]
    assert by_week[0][1].watched == 300  # Saturday the 19th belongs to the earlier week

    by_month = timeline(days, "month", 4, TUE)
    assert [start.month for start, _ in by_month] == [9, 10, 11, 12]
    assert by_month[0][1] is None and by_month[1][1].slouches == 3
    assert [start.year for start, _ in timeline(days, "year", 2, TUE)] == [2025, 2026]


def test_since_totals_the_last_days_including_today():
    days = {
        "2026-12-22": {"watched": 600, "slouching": 60, "slouches": 1},
        "2026-12-16": {"watched": 300, "slouching": 0, "slouches": 0},
        "2026-12-15": {"watched": 900, "slouching": 90, "slouches": 3},
    }
    assert since(days, 7, TUE).watched == 900
    assert since(days, 30, TUE).watched == 1800
    assert since({}, 7, TUE).upright is None


def test_today_is_also_kept_by_the_hour_and_survives_a_restart(tmp_path):
    h = History(tmp_path / "h.json")
    t = feed_hour(h, "good", 60, 0, hour=9)
    t = feed_hour(h, "slouching", 30, t, hour=10)
    feed_hour(h, "good", 30, t, hour=10)
    h.save()
    hours = History(tmp_path / "h.json").hours_today(MON)
    assert list(hours) == ["09", "10"]
    assert hours["09"]["watched"] == pytest.approx(60, abs=0.5)
    assert hours["10"]["slouching"] == pytest.approx(30, abs=0.5)
    assert hours["10"]["slouches"] == 1 and hours["10"]["neck"] == 1
    assert h.today(MON).watched == pytest.approx(120, abs=0.5)  # the day total is unchanged


def test_hours_start_afresh_on_a_new_day(tmp_path):
    h = History(tmp_path / "h.json")
    t = feed_hour(h, "good", 60, 0, hour=23)
    assert h.hours_today(TUE) == {}  # nothing recorded on Tuesday yet
    feed_hour(h, "good", 60, t, hour=0, day=TUE)
    assert list(h.hours_today(TUE)) == ["00"]
    assert h.hours_today(MON) == {}


def test_unreadable_hours_do_not_lose_the_days(tmp_path):
    h = History(tmp_path / "h.json")
    feed_hour(h, "good", 60, 0, hour=9)
    h.save()
    (tmp_path / "h.hours.json").write_text("{broken")
    again = History(tmp_path / "h.json")
    assert again.hours_today(MON) == {} and again.today(MON).watched > 0


def test_hours_table():
    assert hours_table({}) == "Nothing recorded by the hour yet today."
    text = hours_table(
        {
            "10": {"watched": 1800, "slouching": 180, "slouches": 2, "lean": 2},
            "09": {"watched": 3600, "slouching": 0, "slouches": 0},
            "11": {"watched": 0, "slouching": 0, "slouches": 0},
        }
    )
    lines = text.splitlines()
    assert lines[0].split() == [
        "hour", "watched", "upright", "slouches", "per", "hour", "longest", "run", "mostly",
    ]  # fmt: skip
    assert lines[1].split() == ["09:00", "1", "h", "00", "min", "100%", "0", "0.0", "–"]
    assert lines[2].split() == ["10:00", "30", "min", "90%", "2", "4.0", "–", "leaning", "in"]
    assert len(lines) == 3  # an hour with nothing watched is left out


def feed_hour(history, state, seconds, start, hour, day=MON, step=0.2):
    t = start
    for _ in range(round(seconds / step)):
        t += step
        history.record(state, t, day, cause="neck", hour=hour)
    return t


def test_longest_run_without_a_slouch_is_kept_per_day_and_hour(tmp_path):
    h = History(tmp_path / "h.json")
    t = feed_hour(h, "good", 100, 0, hour=9)
    t = feed_hour(h, "slouching", 10, t, hour=9)
    t = feed_hour(h, "good", 40, t, hour=9)
    t = feed_hour(h, "away", 500, t, hour=9)  # being away does not end the run
    t = feed_hour(h, "good", 30, t, hour=9)
    feed_hour(h, "good", 200, t, hour=10)  # the same run, carried into the next hour
    assert h.today(MON).best == pytest.approx(270, abs=1)
    h.save()
    hours = History(tmp_path / "h.json").hours_today(MON)
    assert hours["09"]["best"] == pytest.approx(100, abs=1)
    assert hours["10"]["best"] == pytest.approx(200, abs=1)
    assert History(tmp_path / "h.json").today(MON).best == pytest.approx(270, abs=1)


def test_a_run_counts_only_as_far_as_it_lies_in_the_day(tmp_path):
    h = History(tmp_path / "h.json")
    t = feed_hour(h, "good", 300, 0, hour=23)
    feed_hour(h, "good", 60, t, hour=0, day=TUE)
    assert h.today(MON).best == pytest.approx(300, abs=1)
    assert h.today(TUE).best == pytest.approx(60, abs=1)


def test_longest_run_of_a_period_is_the_longest_of_its_days():
    days = {
        "2026-12-21": {"watched": 600, "slouching": 0, "slouches": 0, "best": 400},
        "2026-12-22": {"watched": 600, "slouching": 0, "slouches": 0, "best": 250},
    }
    assert aggregate(days, "week")["2026-W52"].best == 400
    assert since(days, 2, TUE).best == 400
    assert "6 min 40 s" in table(days, by="week")
    assert [run_length(s) for s in (45, 185, 1800)] == ["45 s", "3 min 05 s", "30 min"]
