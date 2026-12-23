import pytest

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

if not Gtk.init_check():
    pytest.skip("no display", allow_module_level=True)

from hyprposture.config import Config  # noqa: E402
from hyprposture.settings import SettingsWindow, drifts  # noqa: E402

STATUS = {
    "state": "good",
    "camera": "watching",
    "posture": {"neck": 0.45, "face": 0.44, "tilt": -2.0},
    "baseline": {"neck": 0.5, "face": 0.4, "tilt": 1.0},
    "limits": {"neck_drop": 0.12, "lean_in": 0.15, "tilt": 8.0},
    "strain": {"neck": 0.83, "lean": 0.67, "tilt": 0.375},
    "cause": None,
}


def scales(widget):
    found = []
    child = widget.get_first_child()
    while child:
        found += [child] if isinstance(child, Gtk.Scale) else scales(child)
        child = child.get_next_sibling()
    return found


def settle(ms=400):
    loop = GLib.MainLoop()
    GLib.timeout_add(ms, loop.quit)
    loop.run()


def test_drifts_are_in_the_limits_own_units():
    assert drifts(STATUS) == pytest.approx({"neck_drop": 0.1, "lean_in": 0.1, "tilt": 3.0})
    assert drifts({**STATUS, "baseline": None}) is None


def test_dragging_a_slider_reports_one_settled_change():
    changes, previews = [], []
    window = SettingsWindow(Config(), changes.append, lambda c: None, lambda: previews.append(1))
    neck, lean, tilt, delay, release, praise, strength, width = scales(window)
    for value in (0.2, 0.25, 0.3):  # a drag fires repeatedly
        neck.set_value(value)
    settle()
    assert len(changes) == 1
    assert changes[0].limits.neck_drop == pytest.approx(0.3)
    assert changes[0].limits.lean_in == Config().limits.lean_in

    delay.set_value(7.5)
    strength.set_value(0.8)
    settle()
    assert changes[-1].timing.delay == 7.5
    assert changes[-1].glow.strength == pytest.approx(0.8)
    assert changes[-1].limits.neck_drop == pytest.approx(0.3)  # earlier edits are kept

    praise.set_value(0)
    settle()
    assert changes[-1].praise_every == 0
    assert previews == [1]  # only the glow edit asks for a preview
    window.destroy()


def test_live_status_fills_the_meters():
    window = SettingsWindow(Config(), lambda c: None, lambda c: None, lambda: None)
    window.show_status(STATUS)
    meter, label, _ = window._meters["neck_drop"]
    assert meter.drift == pytest.approx(0.1) and label.get_label() == "now 10%"
    window.show_status({**STATUS, "state": "paused"})
    assert meter.drift is None and label.get_label() == ""
    window.destroy()
