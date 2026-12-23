"""Praise for long stretches of good posture."""

from __future__ import annotations

from hyprposture.history import duration

_MAX_STEP = 2.0  # longer gaps (suspend, pause, away) are not counted


class Streak:
    """Time sat well since the warning last came on.

    Being away or paused neither adds to the streak nor ends it; only a
    slouch does.
    """

    def __init__(self) -> None:
        self.seconds = 0.0
        self._praised = 0.0  # the streak length last praised
        self._last_state: str | None = None
        self._last_time: float | None = None

    def update(self, state: str, now: float, every: float) -> float | None:
        """Note the current state; time since the last call goes to the old state.

        Returns the streak length in seconds each time it passes another
        multiple of `every` seconds, otherwise None. `every` of 0 never praises.
        """
        step = 0.0 if self._last_time is None else now - self._last_time
        if self._last_state == "good" and 0 < step <= _MAX_STEP:
            self.seconds += step
        if state == "slouching":
            self.seconds = self._praised = 0.0
        self._last_state, self._last_time = state, now
        if every <= 0:
            return None
        reached = self.seconds // every * every
        if reached <= self._praised:
            return None
        self._praised = reached
        return reached


def praise(seconds: float) -> str:
    """e.g. "30 min of good posture without a slouch. Nice work!"."""
    return f"{duration(seconds)} of good posture without a slouch. Nice work!"
