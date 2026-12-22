"""Collecting a baseline: a short settle period, then a few seconds of samples."""

from __future__ import annotations

from hyprposture.metrics import Posture, typical


class Calibration:
    """One calibration run. Feed it measurements; ask it when it is done.

    The clock starts with the first measurement, so time spent waiting for
    the camera to start does not eat into the run.
    """

    def __init__(self, fps: float = 5.0, settle: float = 2.0, capture: float = 3.0) -> None:
        self.settle = settle
        self.capture = capture
        # Half the frames we expect, so a slow camera setting can still pass.
        self.min_samples = max(3, int(capture * fps * 0.5))
        self.started: float | None = None
        self._samples: list[Posture] = []

    @property
    def duration(self) -> float:
        return self.settle + self.capture

    def add(self, posture: Posture | None, at: float) -> None:
        """Record a measurement; ones taken while settling are ignored."""
        if self.started is None:
            self.started = at
        if posture is not None and self.started + self.settle <= at < self.started + self.duration:
            self._samples.append(posture)

    def done(self, at: float) -> bool:
        return self.started is not None and at >= self.started + self.duration

    def result(self) -> Posture | None:
        """The baseline, or None if too little of the person was visible."""
        if len(self._samples) < self.min_samples:
            return None
        return typical(self._samples)
