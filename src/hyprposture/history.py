"""Per-day totals: time watched, time slouching, number of slouches."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path

KEEP_DAYS = 90
_MAX_STEP = 2.0  # longer gaps (suspend, pause, away) are not counted
_COUNTED = ("good", "slouching")


def history_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / "hyprposture" / "history.json"


@dataclass
class Day:
    watched: float = 0.0  # seconds a posture could be judged
    slouching: float = 0.0  # seconds of that spent slouching
    slouches: int = 0  # how many times the warning came on

    @property
    def upright(self) -> float | None:
        """Share of watched time spent sitting well, 0..1."""
        return 1 - self.slouching / self.watched if self.watched > 0 else None


class History:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or history_path()
        self.days: dict[str, Day] = {}
        self._last_state: str | None = None
        self._last_time: float | None = None
        try:
            stored = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return  # no history yet, or an unreadable file: start afresh
        if not isinstance(stored, dict):
            return
        for key, value in stored.items():
            try:
                self.days[key] = Day(
                    float(value["watched"]), float(value["slouching"]), int(value["slouches"])
                )
            except (KeyError, TypeError, ValueError):
                continue  # skip a damaged day, keep the rest

    def record(self, state: str, now: float, today: date | None = None) -> None:
        """Note the current state; time since the last call goes to the old state."""
        day = self.days.setdefault((today or date.today()).isoformat(), Day())
        step = 0.0 if self._last_time is None else now - self._last_time
        if self._last_state in _COUNTED and 0 < step <= _MAX_STEP:
            day.watched += step
            if self._last_state == "slouching":
                day.slouching += step
        if state == "slouching" and self._last_state != "slouching":
            day.slouches += 1
        self._last_state, self._last_time = state, now

    def today(self, today: date | None = None) -> Day:
        return self.days.get((today or date.today()).isoformat(), Day())

    def save(self) -> None:
        for key in sorted(self.days)[:-KEEP_DAYS]:
            del self.days[key]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        partial = self.path.with_suffix(".part")
        partial.write_text(json.dumps({k: asdict(d) for k, d in self.days.items()}, indent=1))
        partial.replace(self.path)

    def as_dict(self) -> dict:
        return {key: asdict(day) for key, day in sorted(self.days.items())}


def summary(day: Day) -> str:
    """e.g. "Today: 94% upright over 3 h 20 min, 5 slouches"."""
    if day.upright is None:
        return "Today: nothing recorded yet"
    slouches = "1 slouch" if day.slouches == 1 else f"{day.slouches} slouches"
    return f"Today: {day.upright * 100:.0f}% upright over {duration(day.watched)}, {slouches}"


def duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d} min"


def table(days: dict[str, dict], limit: int = 7) -> str:
    """The last few days as text for `hyprposture stats`."""
    if not days:
        return "No history yet."
    lines = [f"{'day':<12}{'watched':>12}{'upright':>10}{'slouches':>10}"]
    for key in sorted(days)[-limit:]:
        day = Day(**days[key])
        upright = "–" if day.upright is None else f"{day.upright * 100:.0f}%"
        lines.append(f"{key:<12}{duration(day.watched):>12}{upright:>10}{day.slouches:>10}")
    return "\n".join(lines)
