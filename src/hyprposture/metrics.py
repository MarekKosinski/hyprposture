"""Turn pose landmarks into body-relative posture measurements.

Everything here is measured against the person's own shoulders, never against
the camera frame, so the numbers stay the same when the chair moves, the
person shifts sideways, or sits closer to or further from the camera.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import median
from typing import Protocol

# MediaPipe pose landmark indices.
LEFT_EAR = 7
RIGHT_EAR = 8
LEFT_SHOULDER = 11
RIGHT_SHOULDER = 12


class Landmark(Protocol):
    x: float  # 0..1 across the frame width
    y: float  # 0..1 down the frame height
    visibility: float


@dataclass(frozen=True)
class Posture:
    """One body-relative posture measurement."""

    neck: float
    """Height of the head above the shoulder line, in shoulder widths.
    Shrinks when the back rounds or the head cranes forward."""

    face: float
    """Ear-to-ear width in shoulder widths. Grows when the head moves
    towards the screen ahead of the shoulders."""

    tilt: float
    """Angle of the shoulder line in degrees; 0 is level."""


def measure(
    landmarks: Sequence[Landmark],
    frame_width: int,
    frame_height: int,
    min_visibility: float = 0.5,
) -> Posture | None:
    """Measure posture from one set of pose landmarks.

    Returns None when the ears or shoulders are not reliably visible.
    """
    if len(landmarks) <= RIGHT_SHOULDER:
        return None

    points = []
    for index in (LEFT_EAR, RIGHT_EAR, LEFT_SHOULDER, RIGHT_SHOULDER):
        lm = landmarks[index]
        if (lm.visibility or 0.0) < min_visibility:
            return None
        points.append((lm.x * frame_width, lm.y * frame_height))
    ear_a, ear_b, sh_a, sh_b = points

    # Order the shoulders left-to-right in the image so tilt stays in ±90°.
    if sh_a[0] > sh_b[0]:
        sh_a, sh_b = sh_b, sh_a
    span_x, span_y = sh_b[0] - sh_a[0], sh_b[1] - sh_a[1]
    shoulder_width = math.hypot(span_x, span_y)
    if shoulder_width < 0.08 * frame_width:
        return None  # too small or side-on to say anything useful

    head_x = (ear_a[0] + ear_b[0]) / 2
    head_y = (ear_a[1] + ear_b[1]) / 2
    # Perpendicular distance from the head to the shoulder line (positive
    # when the head is above it; image y grows downwards).
    head_height = (span_x * (sh_a[1] - head_y) - span_y * (sh_a[0] - head_x)) / shoulder_width

    return Posture(
        neck=head_height / shoulder_width,
        face=math.hypot(ear_b[0] - ear_a[0], ear_b[1] - ear_a[1]) / shoulder_width,
        tilt=math.degrees(math.atan2(span_y, span_x)),
    )


def typical(samples: Iterable[Posture]) -> Posture | None:
    """Median of several measurements; robust to the odd bad frame."""
    samples = list(samples)
    if not samples:
        return None
    return Posture(
        neck=median(s.neck for s in samples),
        face=median(s.face for s in samples),
        tilt=median(s.tilt for s in samples),
    )
