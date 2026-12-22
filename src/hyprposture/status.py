"""The status snapshot sent over the socket, and how to word it for people."""

from __future__ import annotations

from dataclasses import asdict

from hyprposture.judge import SLOUCHING, Limits, Verdict
from hyprposture.metrics import Posture

LABELS = {
    "good": "Posture is good",
    "slouching": "Slouching",
    "away": "Nobody in view",
    "obscured": "Can't see your head and both shoulders",
    "paused": "Paused",
    "calibrating": "Calibrating…",
    "uncalibrated": "Not calibrated yet",
    "no-camera": "Camera unavailable",
}

CAUSES = {
    "neck": "head sinking towards your shoulders",
    "lean": "head too close to the screen",
    "tilt": "leaning to one side",
}


def snapshot(
    verdict: Verdict,
    baseline: Posture | None,
    limits: Limits,
    camera: str,
    paused: bool,
    calibrating: bool,
) -> dict:
    if paused:
        state = "paused"
    elif calibrating:
        state = "calibrating"
    elif camera != "watching":
        state = "no-camera"
    else:
        state = verdict.state
    return {
        "state": state,
        "camera": camera,
        "level": round(verdict.level, 3),
        "cause": verdict.strain.cause if verdict.state == SLOUCHING else None,
        "strain": asdict(verdict.strain),
        "posture": asdict(verdict.posture) if verdict.posture else None,
        "baseline": asdict(baseline) if baseline else None,
        "limits": asdict(limits),
    }


def headline(status: dict) -> str:
    """Short wording of the state, e.g. for the tray."""
    state = status["state"]
    if state == "slouching" and status.get("cause") in CAUSES:
        return f"Slouching: {CAUSES[status['cause']]}"
    if state == "no-camera":
        return f"Camera unavailable: {status['camera']}"
    return LABELS.get(state, state)


def describe(status: dict) -> str:
    """One line with the live numbers, for `status` and `watch`."""
    state = status["state"]
    posture, baseline, limits = status.get("posture"), status.get("baseline"), status["limits"]
    if not posture or state in ("paused", "calibrating", "no-camera", "obscured", "away"):
        return headline(status)
    if not baseline:
        return (
            f"{state:<12} neck {posture['neck']:.3f}  face {posture['face']:.3f}  "
            f"tilt {posture['tilt']:+.1f}°"
        )
    neck = (baseline["neck"] - posture["neck"]) / baseline["neck"] * 100
    lean = (posture["face"] - baseline["face"]) / baseline["face"] * 100
    tilt = posture["tilt"] - baseline["tilt"]
    return (
        f"{state:<12} "
        f"neck drop {neck:+4.0f}% (limit {limits['neck_drop'] * 100:.0f}%)   "
        f"lean in {lean:+4.0f}% (limit {limits['lean_in'] * 100:.0f}%)   "
        f"tilt {tilt:+5.1f}° (limit {limits['tilt']:.0f}°)"
    )
