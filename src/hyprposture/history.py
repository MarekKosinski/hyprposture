"""Per-day totals: time watched, time slouching, number of slouches."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

KEEP_DAYS = 3660  # ten years; a day is a few dozen bytes
PERIODS = ("day", "week", "month", "year")
CAUSES = ("neck", "lean", "tilt")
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
    neck: int = 0  # ... of which: head sinking
    lean: int = 0  # ... leaning in
    tilt: int = 0  # ... leaning sideways

    @property
    def upright(self) -> float | None:
        """Share of watched time spent sitting well, 0..1."""
        return 1 - self.slouching / self.watched if self.watched > 0 else None

    @property
    def slouches_per_hour(self) -> float | None:
        return self.slouches / (self.watched / 3600) if self.watched >= 60 else None

    @property
    def main_cause(self) -> str | None:
        """The most frequent reason for the warning, if any was recorded."""
        counts = {cause: getattr(self, cause) for cause in CAUSES}
        return max(counts, key=counts.get) if any(counts.values()) else None

    def __add__(self, other: Day) -> Day:
        return Day(*(a + b for a, b in zip(_fields(self), _fields(other), strict=True)))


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
                date.fromisoformat(key)
                self.days[key] = Day(
                    float(value["watched"]),
                    float(value["slouching"]),
                    int(value["slouches"]),
                    *(int(value.get(cause, 0)) for cause in CAUSES),
                )
            except (KeyError, TypeError, ValueError, AttributeError):
                continue  # skip a damaged day, keep the rest

    def record(
        self, state: str, now: float, today: date | None = None, cause: str | None = None
    ) -> None:
        """Note the current state; time since the last call goes to the old state.

        `cause` is why the warning is on ("neck", "lean" or "tilt"), if it is.
        """
        day = self.days.setdefault((today or date.today()).isoformat(), Day())
        step = 0.0 if self._last_time is None else now - self._last_time
        if self._last_state in _COUNTED and 0 < step <= _MAX_STEP:
            day.watched += step
            if self._last_state == "slouching":
                day.slouching += step
        if state == "slouching" and self._last_state != "slouching":
            day.slouches += 1
            if cause in CAUSES:
                setattr(day, cause, getattr(day, cause) + 1)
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


def _fields(day: Day) -> tuple:
    return (day.watched, day.slouching, day.slouches, day.neck, day.lean, day.tilt)


def period_of(day: date, by: str) -> str:
    """The label of the period a day falls in, e.g. "2026-W52" or "2026-12"."""
    if by == "week":
        year, week, _ = day.isocalendar()
        return f"{year}-W{week:02d}"
    if by == "month":
        return f"{day.year}-{day.month:02d}"
    if by == "year":
        return str(day.year)
    return day.isoformat()


def aggregate(days: dict[str, dict], by: str = "day") -> dict[str, Day]:
    """Totals per day, ISO week, month or year, oldest first."""
    totals: dict[str, Day] = {}
    for key in sorted(days):
        label = period_of(date.fromisoformat(key), by)
        totals[label] = totals.get(label, Day()) + Day(**days[key])
    return totals


def timeline(
    days: dict[str, dict], by: str, count: int, today: date | None = None
) -> list[tuple[date, Day | None]]:
    """The last `count` periods up to today, without gaps.

    Each entry is the first day of the period and its totals, or None when
    nothing was recorded in it.
    """
    today = today or date.today()
    totals = aggregate(days, by)
    starts: list[date] = []
    cursor = today
    for _ in range(count):
        if by == "week":
            cursor -= timedelta(days=cursor.weekday())
        elif by == "month":
            cursor = cursor.replace(day=1)
        elif by == "year":
            cursor = cursor.replace(month=1, day=1)
        starts.append(cursor)
        cursor -= timedelta(days=1)
    return [(start, totals.get(period_of(start, by))) for start in reversed(starts)]


def since(days: dict[str, dict], count: int, today: date | None = None) -> Day:
    """Totals over the last `count` days, today included."""
    first = ((today or date.today()) - timedelta(days=count - 1)).isoformat()
    total = Day()
    for key, value in days.items():
        if key >= first:
            total += Day(**value)
    return total


def table(days: dict[str, dict], by: str = "day", limit: int = 14) -> str:
    """The last few periods as text for `hyprposture stats`."""
    totals = aggregate(days, by)
    if not totals:
        return "No history yet."
    causes = {"neck": "head sinking", "lean": "leaning in", "tilt": "leaning sideways"}
    lines = [f"{by:<12}{'watched':>12}{'upright':>9}{'slouches':>10}{'per hour':>10}  mostly"]
    for label in list(totals)[-limit:]:
        day = totals[label]
        upright = "–" if day.upright is None else f"{day.upright * 100:.0f}%"
        rate = "–" if day.slouches_per_hour is None else f"{day.slouches_per_hour:.1f}"
        lines.append(
            f"{label:<12}{duration(day.watched):>12}{upright:>9}{day.slouches:>10}{rate:>10}"
            f"  {causes.get(day.main_cause, '')}".rstrip()
        )
    return "\n".join(lines)
