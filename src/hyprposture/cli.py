"""Command line: start the daemon or talk to the running one."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys

from hyprposture import __version__
from hyprposture.config import socket_path
from hyprposture.history import PERIODS, hours_table, table
from hyprposture.ipc import ask
from hyprposture.status import describe, headline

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
    sub.add_parser("settings", help="open the settings window, with live meters")
    sub.add_parser("watch", help="print live measurements in the terminal")
    stats = sub.add_parser(
        "stats", help="time upright and slouching, by hour, day, week, month or year"
    )
    stats.add_argument(
        "--by",
        choices=("hour", *PERIODS),
        default="day",
        help="what one row covers; hour shows today",
    )
    stats.add_argument("--last", type=int, default=14, metavar="N", help="rows to show (14)")
    stats.add_argument("--json", action="store_true", help="every recorded day as JSON")
    stats.add_argument("--window", action="store_true", help="open the charts instead")
    sub.add_parser("doctor", help="check that everything hyprposture needs is in place")
    sub.add_parser("quit", help="stop the running hyprposture")
    args = parser.parse_args(argv)

    if args.command in (None, "run"):
        # Quieten TensorFlow Lite / MediaPipe start-up chatter.
        os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
        os.environ.setdefault("GLOG_minloglevel", "2")
        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
        from hyprposture.daemon import run

        return run()

    if args.command == "doctor":
        from hyprposture.doctor import run

        return run()

    try:
        if args.command == "watch":
            for update in ask(socket_path(), "watch"):
                print(describe(update), flush=True)
            return 0
        command = args.command
        if command == "stats" and args.window:
            command = "stats-window"
        reply = next(ask(socket_path(), command))
    except (FileNotFoundError, ConnectionRefusedError):
        if args.command == "status" and args.waybar:
            print(
                json.dumps(
                    {"text": "", "class": "stopped", "tooltip": "hyprposture is not running"}
                )
            )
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
        print(
            json.dumps(
                {
                    "text": _ICONS.get(reply["state"], "?"),
                    "class": reply["state"],
                    "tooltip": f"hyprposture: {headline(reply)}",
                }
            )
        )
    elif args.command == "status":
        print(describe(reply).strip())
    elif args.command == "stats" and args.window:
        pass  # the daemon has opened the window
    elif args.command == "stats" and args.json:
        print(json.dumps(reply["days"], indent=2))
    elif args.command == "stats" and args.by == "hour":
        print(hours_table(reply.get("hours", {})))
    elif args.command == "stats":
        print(table(reply["days"], args.by, max(1, args.last)))
    elif args.command == "calibrate":
        print("Sit upright and hold still; calibrating for about 5 seconds.")
    elif args.command != "settings":
        print(reply["state"])
    return 0
