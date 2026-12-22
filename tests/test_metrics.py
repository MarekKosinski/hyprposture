import math
from dataclasses import dataclass

import pytest

from hyprposture.metrics import Posture, measure, typical

W, H = 640, 480


@dataclass
class LM:
    x: float = 0.0
    y: float = 0.0
    visibility: float = 1.0


def person(
    cx=0.5, shoulder_y=0.7, shoulder_w=0.4, head_up=0.2, face_w=0.17, scale=1.0, tilt_px=0.0
):
    """Landmarks for a person facing the camera (normalised coordinates)."""
    lms = [LM(visibility=0.0) for _ in range(33)]
    sw, up, fw = shoulder_w * scale, head_up * scale, face_w * scale
    lms[7] = LM(cx + fw / 2, shoulder_y - up)
    lms[8] = LM(cx - fw / 2, shoulder_y - up)
    lms[11] = LM(cx + sw / 2, shoulder_y + tilt_px / H / 2)
    lms[12] = LM(cx - sw / 2, shoulder_y - tilt_px / H / 2)
    return lms


def test_measures_ratios_in_pixels():
    p = measure(person(), W, H)
    assert p.neck == pytest.approx((0.2 * H) / (0.4 * W))
    assert p.face == pytest.approx(0.17 / 0.4)
    assert p.tilt == pytest.approx(0.0)


def test_unchanged_when_person_moves_in_frame():
    a = measure(person(), W, H)
    b = measure(person(cx=0.35, shoulder_y=0.8), W, H)
    assert (b.neck, b.face, b.tilt) == pytest.approx((a.neck, a.face, a.tilt))


def test_unchanged_when_person_moves_closer():
    a = measure(person(), W, H)
    b = measure(person(scale=1.3), W, H)
    assert (b.neck, b.face) == pytest.approx((a.neck, a.face))


def test_slump_lowers_neck_and_lean_in_grows_face():
    upright = measure(person(), W, H)
    assert measure(person(head_up=0.15), W, H).neck < upright.neck
    assert measure(person(face_w=0.2), W, H).face > upright.face


def test_tilt_is_shoulder_line_angle_either_way_round():
    p = measure(person(tilt_px=40), W, H)
    assert p.tilt == pytest.approx(math.degrees(math.atan2(40, 0.4 * W)))
    assert measure(person(tilt_px=-40), W, H).tilt == pytest.approx(-p.tilt)


def test_neck_measured_from_shoulder_line_not_vertically():
    # A head centred over tilted shoulders is as far from the line as before,
    # shortened only by the rotation.
    level = measure(person(), W, H)
    tilted = measure(person(tilt_px=40), W, H)
    assert tilted.neck == pytest.approx(level.neck, rel=0.03)


def test_none_when_a_landmark_is_hidden_or_person_tiny():
    hidden = person()
    hidden[11].visibility = 0.2
    assert measure(hidden, W, H) is None
    assert measure(person(shoulder_w=0.05), W, H) is None
    assert measure([], W, H) is None


def test_typical_is_per_field_median():
    samples = [Posture(0.3, 0.4, 1.0), Posture(0.9, 0.42, 2.0), Posture(0.32, 0.1, 3.0)]
    assert typical(samples) == Posture(0.32, 0.4, 2.0)
    assert typical([]) is None
