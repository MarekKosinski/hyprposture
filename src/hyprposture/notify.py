"""Desktop notifications, when a notification daemon is around."""

from __future__ import annotations

import shutil
import subprocess


def notify(message: str) -> None:
    if not shutil.which("notify-send"):
        return
    subprocess.Popen(
        [
            "notify-send",
            "-a",
            "hyprposture",
            "-t",
            "4000",
            # Replace our previous notification instead of stacking them.
            "-h",
            "string:x-canonical-private-synchronous:hyprposture",
            "hyprposture",
            message,
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
