"""The long-running process: wires camera, judge, glow, tray and socket together.

Everything here runs on the GLib main loop. The camera and socket threads
hand their work over with `GLib.idle_add`.
"""

from __future__ import annotations

import logging
import signal
import subprocess
import threading
import time

from hyprposture import overlay  # isort: skip  (must come before anything loads GTK)
from gi.repository import GLib

from hyprposture import ipc, status
from hyprposture.calibration import Calibration
from hyprposture.camera import Watcher
from hyprposture.config import (
    ConfigError,
    config_path,
    load_baseline,
    load_config,
    save_baseline,
    socket_path,
)
from hyprposture.judge import AWAY, SLOUCHING, Judge, Verdict
from hyprposture.metrics import Posture
from hyprposture.notify import notify
from hyprposture.tray import Tray

log = logging.getLogger(__name__)

_CALIBRATION_COLOR = (0.25, 0.55, 1.0)
_AWAY_FPS = 1.0  # nobody is there: look less often


class Daemon:
    def __init__(self) -> None:
        self.config = load_config()
        self._config_mtime = _mtime()
        self.judge = Judge(load_baseline(), self.config.limits, self.config.timing)
        self.verdict = Verdict(state=self.judge.update(None, time.monotonic()).state)
        self.glow = overlay.Glow(self.config.glow)
        self.loop = GLib.MainLoop()
        self.paused = False
        self.camera_status = "starting"
        self._watcher: Watcher | None = None
        self._previous_watcher: Watcher | None = None
        self._calibration: Calibration | None = None
        self._server: ipc.Server | None = None
        self._tray: Tray | None = None

    # -- lifecycle ---------------------------------------------------------

    def run(self) -> None:
        self._server = ipc.Server(
            socket_path(), lambda command: _on_main_loop(self.handle, command)
        )
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self._quit)
        GLib.timeout_add_seconds(2, self._reload_config_if_changed)
        try:
            self._tray = Tray(self._on_tray_action, self.config.glow.color)
        except GLib.Error as error:
            log.warning("no tray icon: %s", error.message)
        self._start_watching()
        if self.judge.baseline is None:
            notify("Not calibrated yet. Sit upright and run: hyprposture calibrate")
        try:
            self.loop.run()
        finally:
            self._stop_watching()
            if self._previous_watcher:
                self._previous_watcher.join(5)  # let it release the camera
            self._server.close()

    def _quit(self) -> bool:
        self.loop.quit()
        return False

    def _start_watching(self) -> None:
        self._watcher = Watcher(
            self.config.device,
            self.config.fps,
            on_sample=lambda *sample: GLib.idle_add(self._on_sample, *sample),
            on_status=lambda text: GLib.idle_add(self._on_camera_status, text),
            after=self._previous_watcher,
        )
        self._watcher.start()

    def _stop_watching(self) -> None:
        if self._watcher:
            self._watcher.stop()
            self._previous_watcher = self._watcher
            self._watcher = None

    # -- camera thread results (delivered on the main loop) ------------------

    def _on_camera_status(self, text: str) -> bool:
        self.camera_status = text
        self._publish()
        return False

    def _on_sample(self, posture: Posture | None, at: float, present: bool) -> bool:
        if self.paused:
            return False
        if self._calibration is not None:
            self._calibration.add(posture, at)
            if self._calibration.done(at):
                self._finish_calibration(self._calibration)
            return False
        self.verdict = self.judge.update(posture, at, present)
        if self.verdict.state == SLOUCHING:
            self.glow.show(self.verdict.level)
        else:
            self.glow.hide()
        if self._watcher:
            away = self.verdict.state == AWAY
            self._watcher.fps = min(_AWAY_FPS, self.config.fps) if away else self.config.fps
        self._publish()
        return False

    # -- commands ------------------------------------------------------------

    def handle(self, command: str) -> dict:
        if command == "calibrate":
            self._calibrate()
        elif command in ("pause", "resume", "toggle"):
            self._set_paused(not self.paused if command == "toggle" else command == "pause")
        elif command == "quit":
            GLib.idle_add(self._quit)
        return self.snapshot()

    def _on_tray_action(self, action: str) -> None:
        if action == "settings":
            subprocess.Popen(
                ["xdg-open", str(config_path())],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            self.handle(action)

    def _set_paused(self, paused: bool) -> None:
        if paused == self.paused:
            return
        self.paused = paused
        self._calibration = None
        self.judge.reset()
        self.glow.hide()
        if paused:
            self._stop_watching()  # frees the webcam for other apps
            self.camera_status = "released"
        else:
            self.camera_status = "starting"
            self._start_watching()
        self._publish()

    def _calibrate(self) -> None:
        if self._calibration is not None:
            return
        self._set_paused(False)
        calibration = self._calibration = Calibration(time.monotonic())
        if self._watcher:
            self._watcher.fps = self.config.fps
        self.glow.show(0.4, _CALIBRATION_COLOR)
        notify("Sit upright and hold still for a few seconds…")
        # Normally a sample ends the run; this covers a camera that sends none.
        GLib.timeout_add(
            int((calibration.duration + 1.0) * 1000), self._finish_calibration, calibration
        )
        self._publish()

    def _finish_calibration(self, calibration: Calibration) -> bool:
        if self._calibration is not calibration:
            return False  # already finished, or cancelled by a pause
        self._calibration = None
        self.glow.hide()
        baseline = calibration.result()
        if baseline is None:
            notify("Calibration failed: could not see your head and both shoulders.")
        else:
            save_baseline(baseline)
            self.judge.baseline = baseline
            notify("Calibrated. This is now your good posture.")
        self.judge.reset()
        self._publish()
        return False

    # -- config --------------------------------------------------------------

    def _reload_config_if_changed(self) -> bool:
        mtime = _mtime()
        if mtime == self._config_mtime:
            return True
        self._config_mtime = mtime
        try:
            new = load_config()
        except (ConfigError, OSError) as error:
            notify(f"Config not applied: {error}")
            return True
        camera_changed = (new.device, new.fps) != (self.config.device, self.config.fps)
        self.config = new
        self.judge.limits, self.judge.timing = new.limits, new.timing
        self.glow.style = new.glow
        if self._tray:
            self._tray.warning_color = new.glow.color
        if camera_changed and not self.paused:
            self._stop_watching()
            self._start_watching()
        log.info("config reloaded")
        return True

    # -- status --------------------------------------------------------------

    def snapshot(self) -> dict:
        return status.snapshot(
            self.verdict,
            self.judge.baseline,
            self.judge.limits,
            camera=self.camera_status,
            paused=self.paused,
            calibrating=self._calibration is not None,
        )

    def _publish(self) -> None:
        snapshot = self.snapshot()
        if self._tray:
            self._tray.update(snapshot["state"], status.headline(snapshot))
        if self._server:
            self._server.subscribers.publish(snapshot)


def _mtime() -> float:
    try:
        return config_path().stat().st_mtime
    except OSError:
        return 0.0


def _on_main_loop(function, *args):
    """Run `function` on the GLib main loop and wait for its result."""
    done = threading.Event()
    box = {}

    def call():
        try:
            box["value"] = function(*args)
        except Exception as error:  # report rather than kill the main loop
            log.exception("command failed")
            box["value"] = {"error": str(error)}
        done.set()
        return False

    GLib.idle_add(call)
    done.wait(10)
    return box.get("value", {"error": "timed out"})


def run() -> int:
    if ipc.is_served(socket_path()):
        print("hyprposture is already running")
        return 1
    try:
        daemon = Daemon()
    except (ConfigError, RuntimeError) as error:
        print(f"hyprposture: {error}")
        return 1
    daemon.run()
    return 0
