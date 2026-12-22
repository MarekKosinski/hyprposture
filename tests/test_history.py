from datetime import date

import pytest

from hyprposture.history import Day, History, duration, summary, table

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
    h.days = {f"2026-{m:02d}-{d:02d}": Day(1, 0, 0) for m in range(1, 7) for d in range(1, 29)}
    h.save()
    assert len(History(h.path).days) == 90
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


def test_wording():
    assert summary(Day()) == "Today: nothing recorded yet"
    assert summary(Day(12000, 720, 1)) == "Today: 94% upright over 3 h 20 min, 1 slouch"
    assert duration(59 * 60) == "59 min" and duration(3600) == "1 h 00 min"
    text = table({"2026-12-21": {"watched": 7200, "slouching": 720, "slouches": 4}})
    assert "2026-12-21" in text and "2 h 00 min" in text and "90%" in text
    assert table({}) == "No history yet."
