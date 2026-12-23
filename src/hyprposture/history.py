"""Per-day totals: time watched, time slouching, number of slouches.

The current day is also kept hour by hour, in a small file of its own.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta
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
    best: float = 0.0  # seconds of the longest run of sitting well without a slouch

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
        totals = (a + b for a, b in zip(_fields(self), _fields(other), strict=True))
        return Day(*totals, best=max(self.best, other.best))


class History:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or history_path()
        self.days: dict[str, Day] = {}
        self.hours: dict[int, Day] = {}  # the hours of `_hours_day` only
        self._hours_day: str | None = None
        self._hour: int | None = None
        # Time sat well since the last slouch, as far as it lies in this day and this hour.
        self._runs = [0.0, 0.0]
        self._last_state: str | None = None
        self._last_time: float | None = None
        self._load_hours()
        try:
            stored = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return  # no history yet, or an unreadable file: start afresh
        if not isinstance(stored, dict):
            return
        for key, value in stored.items():
            try:
                date.fromisoformat(key)
                self.days[key] = _parse(value)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue  # skip a damaged day, keep the rest

    @property
    def _hours_path(self) -> Path:
        return self.path.with_suffix(".hours.json")

    def _load_hours(self) -> None:
        try:
            stored = json.loads(self._hours_path.read_text())
            date.fromisoformat(stored["date"])
            hours = {int(hour): _parse(value) for hour, value in stored["hours"].items()}
        except (OSError, KeyError, TypeError, ValueError, AttributeError):
            return  # nothing kept, or unreadable: the day's hours start afresh
        self._hours_day = stored["date"]
        self.hours = {hour: day for hour, day in hours.items() if 0 <= hour < 24}

    def record(
        self,
        state: str,
        now: float,
        today: date | None = None,
        cause: str | None = None,
        hour: int | None = None,
    ) -> None:
        """Note the current state; time since the last call goes to the old state.

        `cause` is why the warning is on ("neck", "lean" or "tilt"), if it is.
        `today` and `hour` default to the wall clock.
        """
        clock = datetime.now()
        key = (today or clock.date()).isoformat()
        hour = clock.hour if hour is None else hour
        if key != self._hours_day:
            self._hours_day, self.hours = key, {}
            self._runs = [0.0, 0.0]
        if hour != self._hour:
            self._hour = hour
            self._runs[1] = 0.0
        buckets = (self.days.setdefault(key, Day()), self.hours.setdefault(hour, Day()))
        step = 0.0 if self._last_time is None else now - self._last_time
        started = state == "slouching" and self._last_state != "slouching"
        if state == "slouching":
            self._runs = [0.0, 0.0]
        for index, bucket in enumerate(buckets):
            if self._last_state in _COUNTED and 0 < step <= _MAX_STEP:
                bucket.watched += step
                if self._last_state == "slouching":
                    bucket.slouching += step
                elif state != "slouching":
                    self._runs[index] += step
                    bucket.best = max(bucket.best, self._runs[index])
            if started:
                bucket.slouches += 1
                if cause in CAUSES:
                    setattr(bucket, cause, getattr(bucket, cause) + 1)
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
        partial = self._hours_path.with_suffix(".part")
        hours = {str(hour): asdict(day) for hour, day in sorted(self.hours.items())}
        partial.write_text(json.dumps({"date": self._hours_day, "hours": hours}, indent=1))
        partial.replace(self._hours_path)

    def as_dict(self) -> dict:
        return {key: asdict(day) for key, day in sorted(self.days.items())}

    def hours_today(self, today: date | None = None) -> dict[str, dict]:
        """Today's totals per hour of the day, {"09": totals, …}, earliest first."""
        if self._hours_day != (today or date.today()).isoformat():
            return {}
        return {f"{hour:02d}": asdict(day) for hour, day in sorted(self.hours.items())}


def summary(day: Day) -> str:
    """e.g. "Today: 94% upright over 3 h 20 min, 5 slouches"."""
    if day.upright is None:
        return "Today: nothing recorded yet"
    slouches = "1 slouch" if day.slouches == 1 else f"{day.slouches} slouches"
    return f"Today: {day.upright * 100:.0f}% upright over {duration(day.watched)}, {slouches}"


def run_length(seconds: float) -> str:
    """Like `duration`, but to the second for short runs: "45 s", "3 min 05 s"."""
    seconds = round(seconds)
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 600:
        return f"{seconds // 60} min {seconds % 60:02d} s"
    return duration(seconds)


def duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60:02d} min"


def _parse(value: dict) -> Day:
    return Day(
        float(value["watched"]),
        float(value["slouching"]),
        int(value["slouches"]),
        *(int(value.get(cause, 0)) for cause in CAUSES),
        best=float(value.get("best", 0.0)),
    )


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
    return _rows(by, dict(list(totals.items())[-limit:]))


def hours_table(hours: dict[str, dict]) -> str:
    """Today hour by hour as text for `hyprposture stats --by hour`."""
    totals = {f"{hour}:00": Day(**value) for hour, value in sorted(hours.items())}
    totals = {label: day for label, day in totals.items() if day.watched > 0}
    if not totals:
        return "Nothing recorded by the hour yet today."
    return _rows("hour", totals)


def _rows(by: str, totals: dict[str, Day]) -> str:
    causes = {"neck": "head sinking", "lean": "leaning in", "tilt": "leaning sideways"}
    lines = [
        f"{by:<12}{'watched':>12}{'upright':>9}{'slouches':>10}{'per hour':>10}"
        f"{'longest run':>13}  mostly"
    ]
    for label, day in totals.items():
        upright = "–" if day.upright is None else f"{day.upright * 100:.0f}%"
        rate = "–" if day.slouches_per_hour is None else f"{day.slouches_per_hour:.1f}"
        best = run_length(day.best) if day.best > 0 else "–"
        lines.append(
            f"{label:<12}{duration(day.watched):>12}{upright:>9}{day.slouches:>10}{rate:>10}"
            f"{best:>13}"
            f"  {causes.get(day.main_cause, '')}".rstrip()
        )
    return "\n".join(lines)
