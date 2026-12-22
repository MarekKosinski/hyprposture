"""Collecting a baseline: a short settle period, then a few seconds of samples."""

from __future__ import annotations

from hyprposture.metrics import Posture, typical


class Calibration:
    """One calibration run. Feed it measurements; ask it when it is done."""

    def __init__(
        self,
        started: float,
        settle: float = 2.0,
        capture: float = 3.0,
        min_samples: int = 8,
    ) -> None:
        self.started = started
        self.settle = settle
        self.capture = capture
        self.min_samples = min_samples
        self._samples: list[Posture] = []

    @property
    def duration(self) -> float:
        return self.settle + self.capture

    def add(self, posture: Posture | None, at: float) -> None:
        """Record a measurement; ones taken while settling are ignored."""
        if posture is not None and self.started + self.settle <= at < self.started + self.duration:
            self._samples.append(posture)

    def done(self, at: float) -> bool:
        return at >= self.started + self.duration

    def result(self) -> Posture | None:
        """The baseline, or None if too little of the person was visible."""
        if len(self._samples) < self.min_samples:
            return None
        return typical(self._samples)
