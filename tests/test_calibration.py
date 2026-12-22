from hyprposture.calibration import Calibration
from hyprposture.metrics import Posture

GOOD = Posture(0.5, 0.4, 1.0)
FIDGET = Posture(0.2, 0.6, 9.0)


def feed(cal, posture, start, end, step=0.2):
    t = start
    while t < end:
        cal.add(posture, t)
        t += step


def test_uses_only_samples_after_settling():
    cal = Calibration(started=100.0)
    feed(cal, FIDGET, 100.0, 101.9)
    feed(cal, GOOD, 102.0, 105.0)
    feed(cal, FIDGET, 105.0, 106.0)  # late samples are ignored too
    assert not cal.done(104.9) and cal.done(105.0)
    assert cal.result() == GOOD


def test_fails_when_the_person_was_mostly_not_visible():
    cal = Calibration(started=0.0)
    feed(cal, None, 0.0, 5.0)
    feed(cal, GOOD, 2.0, 3.0)  # only 5 samples
    assert cal.result() is None


def test_result_is_the_median_so_one_twitch_does_not_matter():
    cal = Calibration(started=0.0)
    feed(cal, GOOD, 2.0, 4.8)
    cal.add(FIDGET, 4.9)
    assert cal.result() == GOOD
