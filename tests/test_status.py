from hyprposture.judge import GOOD, SLOUCHING, Limits, Strain, Verdict
from hyprposture.metrics import Posture
from hyprposture.status import describe, headline, snapshot

BASE = Posture(0.5, 0.4, 1.0)
LIMITS = Limits()


SITTING_WELL = Verdict(state=GOOD, posture=BASE)


def snap(verdict=SITTING_WELL, baseline=BASE, camera="watching", **flags):
    flags = {"paused": False, "calibrating": False, **flags}
    return snapshot(verdict, baseline, LIMITS, camera=camera, **flags)


def test_state_precedence():
    assert snap()["state"] == "good"
    assert snap(camera="cannot open /dev/video0")["state"] == "no-camera"
    assert snap(camera="starting", calibrating=True)["state"] == "calibrating"
    assert snap(calibrating=True, paused=True)["state"] == "paused"


def test_cause_only_while_slouching():
    strained = Strain(neck=0.3, lean=1.8, tilt=0.1)
    assert snap(Verdict(GOOD, 0.0, strained, BASE))["cause"] is None
    slouching = snap(Verdict(SLOUCHING, 0.5, strained, BASE))
    assert slouching["cause"] == "lean"
    assert headline(slouching) == "Slouching: head too close to the screen"


def test_headline_explains_camera_trouble():
    status = snap(camera="cannot open /dev/video0 (missing or in use)")
    assert headline(status) == "Camera unavailable: cannot open /dev/video0 (missing or in use)"
    assert describe(status) == headline(status)


def test_describe_shows_drift_against_limits():
    now = Posture(0.45, 0.44, 4.0)
    line = describe(snap(Verdict(GOOD, 0.0, Strain(), now)))
    assert "neck drop  +10% (limit 12%)" in line
    assert "lean in  +10% (limit 15%)" in line
    assert "tilt  +3.0° (limit 8°)" in line


def test_describe_shows_raw_numbers_before_calibration():
    line = describe(snap(Verdict("uncalibrated", posture=BASE), baseline=None))
    assert "neck 0.500" in line and "limit" not in line


def test_describe_falls_back_to_the_headline_without_numbers():
    assert describe(snap(paused=True)) == "Paused"
    assert describe(snap(Verdict("away"))) == "Nobody in view"
