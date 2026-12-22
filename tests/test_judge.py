import pytest

from hyprposture.judge import (
    AWAY,
    GOOD,
    OBSCURED,
    SLOUCHING,
    UNCALIBRATED,
    Judge,
    Limits,
    Timing,
    strain,
)
from hyprposture.metrics import Posture

BASE = Posture(neck=0.40, face=0.42, tilt=2.0)
UPRIGHT = BASE
SLUMPED = Posture(neck=0.30, face=0.42, tilt=2.0)  # 25% drop, limit is 12%
STEP = 0.2


def run(judge, posture, seconds, start):
    """Feed the same posture for a while; return (verdict, end time)."""
    t, verdict = start, None
    for _ in range(round(seconds / STEP)):
        t += STEP
        verdict = judge.update(posture, t)
    return verdict, t


def make(**timing):
    return Judge(BASE, Limits(), Timing(smoothing=0.0, **timing))


def test_strain_is_drift_over_limit():
    s = strain(BASE, Posture(neck=0.352, face=0.4515, tilt=-2.0), Limits(0.12, 0.15, 8.0))
    assert s.neck == pytest.approx(1.0)
    assert s.lean == pytest.approx(0.5)
    assert s.tilt == pytest.approx(0.5)
    assert s.cause == "neck"


def test_strain_ignores_improvement_and_disabled_checks():
    better = Posture(neck=0.5, face=0.3, tilt=2.0)
    assert strain(BASE, better, Limits()).worst == 0
    assert strain(BASE, SLUMPED, Limits(neck_drop=0)).worst == 0


def test_warns_only_after_the_delay():
    judge = make(delay=4.0)
    verdict, t = run(judge, SLUMPED, 3.6, 0)
    assert verdict.state == GOOD
    verdict, _ = run(judge, SLUMPED, 0.8, t)
    assert verdict.state == SLOUCHING and verdict.level > 0


def test_short_dips_never_add_up_to_a_warning():
    judge = make(delay=4.0)
    t = 0
    for _ in range(20):
        verdict, t = run(judge, SLUMPED, 1.0, t)
        assert verdict.state == GOOD
        verdict, t = run(judge, UPRIGHT, 2.0, t)
    assert verdict.state == GOOD


def test_clears_after_release_and_delay_starts_over():
    judge = make(delay=2.0, release=1.0)
    _, t = run(judge, SLUMPED, 3.0, 0)
    verdict, t = run(judge, UPRIGHT, 0.6, t)
    assert verdict.state == SLOUCHING
    verdict, t = run(judge, UPRIGHT, 0.6, t)
    assert verdict.state == GOOD
    verdict, _ = run(judge, SLUMPED, 1.6, t)
    assert verdict.state == GOOD


def test_hovering_at_the_limit_does_not_flicker():
    judge = make(delay=1.0, release=1.0)
    _, t = run(judge, SLUMPED, 2.0, 0)
    just_under = Posture(neck=0.40 * (1 - 0.12 * 0.9), face=0.42, tilt=2.0)
    verdict, _ = run(judge, just_under, 3.0, t)
    assert verdict.state == SLOUCHING


def test_level_grows_with_strain():
    mild, severe = make(delay=0.4), make(delay=0.4)
    a, _ = run(mild, Posture(0.34, 0.42, 2.0), 1.0, 0)
    b, _ = run(severe, Posture(0.20, 0.42, 2.0), 1.0, 0)
    assert 0 < a.level < b.level == 1.0


def test_goes_away_when_nobody_is_visible_and_forgets_the_slouch():
    judge = make(delay=1.0, away_after=3.0)
    _, t = run(judge, SLUMPED, 2.0, 0)
    verdict, t = run(judge, None, 2.0, t)
    assert verdict.state == SLOUCHING
    verdict, t = run(judge, None, 2.0, t)
    assert verdict.state == AWAY and verdict.level == 0
    verdict, _ = run(judge, SLUMPED, 0.6, t)
    assert verdict.state == GOOD


def test_obscured_when_someone_is_there_but_cannot_be_measured():
    judge = make(away_after=3.0)
    t = 0.0
    for _ in range(20):
        t += STEP
        verdict = judge.update(None, t, present=True)
    assert verdict.state == OBSCURED
    assert judge.update(None, t + STEP, present=False).state == AWAY


def test_a_stall_is_not_counted_as_bad_posture():
    judge = make(delay=4.0)
    judge.update(SLUMPED, 0.0)
    assert judge.update(SLUMPED, 500.0).state == GOOD


def test_smoothing_ignores_a_single_bad_frame():
    judge = Judge(BASE, Limits(), Timing(delay=0.0, smoothing=1.0))
    t = 0
    _, t = run(judge, UPRIGHT, 1.0, t)
    assert judge.update(SLUMPED, t + STEP).state == GOOD


def test_uncalibrated_reports_posture_but_never_warns():
    judge = Judge(None)
    verdict, _ = run(judge, SLUMPED, 10.0, 0)
    assert verdict.state == UNCALIBRATED and verdict.posture == SLUMPED
