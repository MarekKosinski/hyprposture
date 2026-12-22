"""Decide, over time, whether posture has slipped far enough to warn about.

Pure logic: feed it measurements with timestamps, read back a verdict.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass

from hyprposture.metrics import Posture, typical

GOOD = "good"
SLOUCHING = "slouching"
AWAY = "away"
OBSCURED = "obscured"  # someone is there, but head and shoulders are not all visible
UNCALIBRATED = "uncalibrated"


@dataclass(frozen=True)
class Limits:
    """How far each measurement may drift from the baseline. 0 disables a check."""

    neck_drop: float = 0.12  # fraction of baseline head height lost
    lean_in: float = 0.15  # fraction the face grew relative to the shoulders
    tilt: float = 8.0  # degrees the shoulder line moved


@dataclass(frozen=True)
class Timing:
    delay: float = 4.0  # seconds of bad posture before the warning shows
    release: float = 1.0  # seconds of good posture before it clears
    away_after: float = 3.0  # seconds without a person before going idle
    smoothing: float = 0.8  # seconds of measurements to take the median over


@dataclass(frozen=True)
class Strain:
    """Drift from the baseline, each as a multiple of its limit (1.0 = at the limit)."""

    neck: float = 0.0
    lean: float = 0.0
    tilt: float = 0.0

    @property
    def worst(self) -> float:
        return max(self.neck, self.lean, self.tilt)

    @property
    def cause(self) -> str:
        return max(
            ("neck", self.neck), ("lean", self.lean), ("tilt", self.tilt), key=lambda p: p[1]
        )[0]


def strain(baseline: Posture, now: Posture, limits: Limits) -> Strain:
    def ratio(drift: float, limit: float) -> float:
        return max(0.0, drift) / limit if limit > 0 else 0.0

    neck_drop = (baseline.neck - now.neck) / baseline.neck if baseline.neck > 0 else 0.0
    lean_in = (now.face - baseline.face) / baseline.face if baseline.face > 0 else 0.0
    return Strain(
        neck=ratio(neck_drop, limits.neck_drop),
        lean=ratio(lean_in, limits.lean_in),
        tilt=ratio(abs(now.tilt - baseline.tilt), limits.tilt),
    )


@dataclass(frozen=True)
class Verdict:
    state: str = UNCALIBRATED
    level: float = 0.0  # 0..1, how strongly to warn; 0 unless slouching
    strain: Strain = Strain()
    posture: Posture | None = None  # smoothed measurement, if a person is visible


# Once posture counts as bad it must improve to this fraction of the limit to
# count as good again, so hovering at the limit does not flicker.
_RECOVER_AT = 0.85
# Strain at which the warning reaches full strength.
_FULL_AT = 2.5


class Judge:
    def __init__(
        self,
        baseline: Posture | None = None,
        limits: Limits = Limits(),
        timing: Timing = Timing(),
    ) -> None:
        self.baseline = baseline
        self.limits = limits
        self.timing = timing
        self._recent: deque[tuple[float, Posture]] = deque()
        self.reset()

    def reset(self) -> None:
        self._recent.clear()
        self._last_time: float | None = None
        self._last_seen: float | None = None
        self._bad = False
        self._bad_for = 0.0
        self._good_for = 0.0
        self._warning = False
        self._verdict = Verdict(state=GOOD if self.baseline else UNCALIBRATED)

    def update(self, posture: Posture | None, now: float, present: bool = False) -> Verdict:
        """Feed one measurement.

        `posture` is None when it could not be measured; `present` then says
        whether a person was in view at all.
        """
        # Cap the step so a stall (suspend, camera hiccup) is not counted as
        # seconds of bad posture.
        step = 0.0 if self._last_time is None else min(max(now - self._last_time, 0.0), 1.0)
        self._last_time = now

        if posture is None:
            if self._last_seen is None or now - self._last_seen >= self.timing.away_after:
                self._recent.clear()
                self._bad = self._warning = False
                self._bad_for = self._good_for = 0.0
                if self.baseline is None:
                    state = UNCALIBRATED
                else:
                    state = OBSCURED if present else AWAY
                self._verdict = Verdict(state=state)
            return self._verdict
        self._last_seen = now

        self._recent.append((now, posture))
        while self._recent and now - self._recent[0][0] > self.timing.smoothing:
            self._recent.popleft()
        smoothed = typical(p for _, p in self._recent)

        if self.baseline is None:
            self._verdict = Verdict(state=UNCALIBRATED, posture=smoothed)
            return self._verdict

        current = strain(self.baseline, smoothed, self.limits)
        self._bad = current.worst >= (_RECOVER_AT if self._bad else 1.0)

        if self._bad:
            self._bad_for = min(self._bad_for + step, self.timing.delay)
            self._good_for = 0.0
            if self._bad_for >= self.timing.delay:
                self._warning = True
        else:
            self._bad_for = max(self._bad_for - step, 0.0)
            self._good_for += step
            if self._warning and self._good_for >= self.timing.release:
                self._warning = False
                self._bad_for = 0.0

        level = 0.0
        if self._warning:
            level = min(max((current.worst - 1.0) / (_FULL_AT - 1.0), 0.0), 1.0)
        self._verdict = Verdict(
            state=SLOUCHING if self._warning else GOOD,
            level=level,
            strain=current,
            posture=smoothed,
        )
        return self._verdict
