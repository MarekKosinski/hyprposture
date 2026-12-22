"""Command line: start the daemon or talk to the running one."""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import sys

from hyprposture import __version__
from hyprposture.config import socket_path

_ICONS = {
    "good": "󰋑",
    "slouching": "󰋔",
    "away": "󰒲",
    "obscured": "󰈉",
    "paused": "󰏤",
    "calibrating": "󰆤",
    "uncalibrated": "󰀦",
    "no-camera": "󰗟",
}


def _ask(command: str):
    """Send a command to the daemon; yield each JSON reply line."""
    with socket.socket(socket.AF_UNIX) as conn:
        conn.connect(str(socket_path()))
        conn.sendall(command.encode() + b"\n")
        with conn.makefile() as replies:
            for line in replies:
                yield json.loads(line)


def describe(status: dict) -> str:
    """One line of plain text for a status snapshot."""
    state = status["state"]
    if state == "no-camera":
        return f"no camera: {status['camera']}"
    posture, baseline, limits = status.get("posture"), status.get("baseline"), status["limits"]
    if state == "obscured":
        return "obscured: can't see your head and both shoulders"
    if not posture or state in ("paused", "calibrating"):
        return state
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hyprposture",
        description="Posture reminder for Hyprland. With no command, starts watching.",
    )
    parser.add_argument("--version", action="version", version=f"hyprposture {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="command")
    sub.add_parser("run", help="start watching (the default)")
    sub.add_parser("calibrate", help="record your current posture as the good one")
    sub.add_parser("pause", help="stop watching and release the webcam")
    sub.add_parser("resume", help="start watching again")
    sub.add_parser("toggle", help="pause if watching, resume if paused")
    status = sub.add_parser("status", help="show the current state")
    status.add_argument("--json", action="store_true", help="full details as JSON")
    status.add_argument("--waybar", action="store_true", help="JSON for a Waybar custom module")
    sub.add_parser("watch", help="print live measurements, for tuning the limits")
    sub.add_parser("quit", help="stop the running hyprposture")
    args = parser.parse_args(argv)

    if args.command in (None, "run"):
        # Quieten TensorFlow Lite / MediaPipe start-up chatter.
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        os.environ.setdefault("GLOG_minloglevel", "2")
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
        from hyprposture.daemon import run

        return run()

    try:
        if args.command == "watch":
            for update in _ask("watch"):
                print(describe(update), flush=True)
            return 0
        reply = next(_ask(args.command))
    except (FileNotFoundError, ConnectionRefusedError):
        if args.command == "status" and args.waybar:
            print(json.dumps({"text": "", "class": "stopped", "tooltip": "hyprposture is not running"}))
            return 0
        print("hyprposture is not running (start it with: hyprposture)", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 0

    if "error" in reply:
        print(f"hyprposture: {reply['error']}", file=sys.stderr)
        return 1
    if args.command == "status" and args.json:
        print(json.dumps(reply, indent=2))
    elif args.command == "status" and args.waybar:
        print(json.dumps({
            "text": _ICONS.get(reply["state"], "?"),
            "class": reply["state"],
            "tooltip": f"Posture: {describe(reply).strip()}",
        }))
    elif args.command == "status":
        print(describe(reply).strip())
    elif args.command == "calibrate":
        print("Sit upright and hold still; calibrating for about 5 seconds.")
    else:
        print(reply["state"])
    return 0
