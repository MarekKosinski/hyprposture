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
    cal = Calibration()
    assert not cal.done(1e9)  # the clock has not started yet
    feed(cal, FIDGET, 100.0, 101.9)
    feed(cal, GOOD, 102.0, 105.0)
    feed(cal, FIDGET, 105.0, 106.0)  # late samples are ignored too
    assert not cal.done(104.9) and cal.done(105.0)
    assert cal.result() == GOOD


def test_fails_when_the_person_was_mostly_not_visible():
    cal = Calibration()
    feed(cal, None, 0.0, 5.0)
    feed(cal, GOOD, 2.0, 3.0)  # only 5 of the 7 needed at 5 fps
    assert cal.result() is None


def test_result_is_the_median_so_one_twitch_does_not_matter():
    cal = Calibration()
    cal.add(None, 0.0)
    feed(cal, GOOD, 2.0, 4.8)
    cal.add(FIDGET, 4.9)
    assert cal.result() == GOOD


def test_a_slow_frame_rate_can_still_calibrate():
    cal = Calibration(fps=1)
    feed(cal, GOOD, 0.0, 5.0, step=1.0)  # 3 samples land in the capture window
    assert cal.result() == GOOD


def test_clock_starts_with_the_first_measurement():
    cal = Calibration()
    feed(cal, GOOD, 50.0, 55.0)  # the camera took a while to start
    assert cal.done(55.0) and cal.result() == GOOD
