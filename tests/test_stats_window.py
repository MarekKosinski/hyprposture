from datetime import date

import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

if not Gtk.init_check():
    pytest.skip("no display", allow_module_level=True)

from hyprposture.history import Day  # noqa: E402
from hyprposture.stats_window import (  # noqa: E402
    StatsWindow,
    describe_hour,
    describe_period,
    nice_top,
    period_name,
)

TUE = date(2026, 12, 22)


# Month and weekday names follow the user's locale, so build them the same way.
LONG_DAY = f"{TUE:%a} 22 {TUE:%b} 2026"


def test_period_names():
    assert period_name(TUE, "day") == f"22 {TUE:%b}"
    assert period_name(TUE, "day", long=True) == LONG_DAY
    assert period_name(date(2026, 12, 21), "week") == "W52"
    assert period_name(date(2026, 12, 21), "week", long=True) == f"Week 52, from 21 {TUE:%b} 2026"
    assert period_name(date(2026, 12, 1), "month") == f"{TUE:%b}"
    assert period_name(date(2026, 1, 1), "month") == f"{date(2026, 1, 1):%b} 26"
    assert period_name(date(2026, 12, 1), "month", long=True) == f"{TUE:%B} 2026"
    assert period_name(date(2026, 1, 1), "year") == "2026"


def test_tooltip_text():
    assert describe_period(TUE, "day", None) == f"{LONG_DAY}\nNothing recorded"
    text = describe_period(TUE, "day", Day(7200, 720, 4, neck=3, tilt=1))
    assert text == (
        f"{LONG_DAY}\n90% upright over 2 h 00 min\n4 slouches (2.0 per hour)\nMostly head sinking"
    )
    text = describe_period(TUE, "day", Day(7200, 720, 4, best=454))
    assert text.endswith("Longest run without a slouch: 7 min 34 s")


def test_axis_tops_are_round():
    assert [nice_top(v) for v in (0, 0.7, 1.2, 3.4, 9, 13, 48, 180)] == [
        1, 1, 2, 5, 10, 20, 50, 200,
    ]  # fmt: skip


def test_window_fills_tiles_and_charts_and_switches_view():
    today = date.today().isoformat()
    days = {today: {"watched": 7200, "slouching": 720, "slouches": 4, "neck": 4}}
    window = StatsWindow(lambda: days)
    span, figure, detail = window._tiles[0]
    assert figure.get_label() == "90%" and detail.get_label() == "upright over 2 h 00 min"
    assert len(window._upright._values) == 30
    assert window._upright._values[-1] == pytest.approx(0.9)
    assert window._rate._values[-1] == pytest.approx(2.0)
    assert window._watched._values[-1] == pytest.approx(2.0)
    assert window._best._values[-1] is None  # recorded before runs were kept
    assert window._upright._values[0] is None  # a day with nothing recorded

    window._by, window._count = "month", 24
    window._refresh()
    assert len(window._upright._values) == 24 and window._upright._values[-1] is not None
    window.close()


def test_today_view_shows_each_hour_in_minutes():
    hours = {"09": {"watched": 1800, "slouching": 180, "slouches": 2, "lean": 2}}
    window = StatsWindow(dict, lambda: hours)
    window._by, window._count = "hour", 24
    window._refresh()
    assert window._upright._labels[0] == "00" and window._upright._labels[-1] == "23"
    assert window._upright._values[9] == pytest.approx(0.9)
    assert window._rate._values[9] == pytest.approx(4.0)
    assert window._watched._values[9] == pytest.approx(30)
    assert window._watched_heading.get_label() == "Minutes watched"
    assert [v for i, v in enumerate(window._upright._values) if i != 9] == [None] * 23
    assert window._upright._tooltips[9].startswith("09:00 to 10:00\n90% upright over 30 min")
    assert describe_hour(23, None) == "23:00 to 24:00\nNothing recorded"

    window._by, window._count = "day", 30
    window._refresh()
    assert window._watched_heading.get_label() == "Hours watched"
    window.close()


def test_window_copes_with_no_history():
    window = StatsWindow(dict)
    assert window._tiles[0][1].get_label() == "–"
    assert all(value is None for value in window._upright._values)
    window.close()
