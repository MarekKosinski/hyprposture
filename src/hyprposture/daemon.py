"""The long-running process: wires camera, judge, glow, tray and socket together.

Everything here runs on the GLib main loop. The camera and socket threads
hand their work over with `GLib.idle_add`.
"""

from __future__ import annotations

import logging
import signal
import threading
import time

from hyprposture import overlay  # isort: skip  (must come before anything loads GTK)
from gi.repository import GLib

from hyprposture import ipc, status
from hyprposture.calibration import Calibration
from hyprposture.camera import Watcher
from hyprposture.config import (
    Config,
    ConfigError,
    ConfigFile,
    load_baseline,
    save_baseline,
    socket_path,
)
from hyprposture.history import History, summary
from hyprposture.judge import AWAY, GOOD, SLOUCHING, UNCALIBRATED, Judge, Verdict
from hyprposture.metrics import Posture
from hyprposture.notify import notify
from hyprposture.praise import Streak, praise
from hyprposture.settings import SettingsWindow
from hyprposture.stats_window import StatsWindow
from hyprposture.tray import Tray

log = logging.getLogger(__name__)

_CALIBRATION_COLOR = (0.25, 0.55, 1.0)
_AWAY_FPS = 1.0  # nobody is there: look less often
_PREVIEW_SECONDS = 1.5  # how long the glow shows after editing its look
_CAMERA_START_SECONDS = 15.0  # how long calibration waits for a first picture


class Daemon:
    def __init__(self) -> None:
        self._config_file = ConfigFile()
        self.config = self._config_file.load()
        self.judge = Judge(load_baseline(), self.config.limits, self.config.timing)
        self.verdict = Verdict()
        self._reset_judge()
        self.glow = overlay.Glow(self.config.glow)
        self.loop = GLib.MainLoop()
        self.paused = False
        self.camera_status = "starting"
        self._watcher: Watcher | None = None
        self._previous_watcher: Watcher | None = None
        self._calibration: Calibration | None = None
        self._server: ipc.Server | None = None
        self._tray: Tray | None = None
        self._settings: SettingsWindow | None = None
        self._stats: StatsWindow | None = None
        self.history = History()
        self._streak = Streak()
        self._preview_until = 0.0

    # -- lifecycle ---------------------------------------------------------

    def run(self) -> None:
        self._server = ipc.Server(
            socket_path(), lambda command: _on_main_loop(self.handle, command)
        )
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, self._quit)
        GLib.timeout_add_seconds(2, self._reload_config_if_changed)
        GLib.timeout_add_seconds(60, self._save_history)
        try:
            self._tray = Tray(self.handle, self.config.glow.color)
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
            self._save_history()

    def _save_history(self) -> bool:
        try:
            self.history.save()
        except OSError as error:
            log.warning("could not save history: %s", error)
        return True

    def _quit(self) -> bool:
        self.loop.quit()
        return False

    def _reset_judge(self) -> None:
        """Forget what was seen so far, e.g. after a pause or a new baseline."""
        self.judge.reset()
        self.verdict = Verdict(state=GOOD if self.judge.baseline else UNCALIBRATED)

    def _start_watching(self) -> None:
        # Results are tagged with their watcher so a stopped one's stragglers
        # can be told apart from the current one's.
        watcher = self._watcher = Watcher(
            self.config.device,
            self.config.fps,
            on_sample=lambda *sample: GLib.idle_add(self._on_sample, watcher, *sample),
            on_status=lambda text: GLib.idle_add(self._on_camera_status, watcher, text),
            after=self._previous_watcher,
        )
        watcher.start()

    def _stop_watching(self) -> None:
        if self._watcher:
            self._watcher.stop()
            self._previous_watcher = self._watcher
            self._watcher = None

    # -- camera thread results (delivered on the main loop) ------------------

    def _on_camera_status(self, watcher: Watcher, text: str) -> bool:
        if watcher is self._watcher:
            self.camera_status = text
            self._publish()
        return False

    def _on_sample(
        self, watcher: Watcher, posture: Posture | None, at: float, present: bool
    ) -> bool:
        if watcher is not self._watcher:
            return False
        if self._calibration is not None:
            if self.camera_status == "watching":  # the run starts once the camera delivers
                self._calibration.add(posture, at)
            if self._calibration.done(at):
                self._finish_calibration(self._calibration)
            return False
        self.verdict = self.judge.update(posture, at, present)
        self._show_verdict()
        if self._watcher:
            away = self.verdict.state == AWAY
            self._watcher.fps = min(_AWAY_FPS, self.config.fps) if away else self.config.fps
        self._publish()
        return False

    # -- commands ------------------------------------------------------------

    def handle(self, command: str) -> dict:
        if command == "stats":
            return {"days": self.history.as_dict(), "hours": self.history.hours_today()}
        if command == "calibrate":
            self._calibrate()
        elif command in ("pause", "resume", "toggle"):
            self._set_paused(not self.paused if command == "toggle" else command == "pause")
        elif command == "settings":
            self._open_settings()
        elif command == "stats-window":
            self._open_stats()
        elif command == "quit":
            GLib.idle_add(self._quit)
        return self.snapshot()

    def _show_verdict(self) -> None:
        if time.monotonic() < self._preview_until or self._calibration is not None:
            return  # the glow is busy previewing a setting or marking calibration
        if self.verdict.state == SLOUCHING and not self.paused:
            self.glow.show(self.verdict.level)
        else:
            self.glow.hide()

    # -- settings window -------------------------------------------------------

    def _open_settings(self) -> None:
        if self._settings is None:
            self._settings = SettingsWindow(
                self.config,
                on_change=self._on_settings_changed,
                on_command=self.handle,
                on_glow_edit=self._preview_glow,
            )
            self._settings.connect("close-request", self._on_settings_closed)
            self._settings.show_status(self.snapshot())
        self._settings.present()

    def _open_stats(self) -> None:
        if self._stats is None:
            self._stats = StatsWindow(self.history.as_dict, self.history.hours_today)
            self._stats.connect("close-request", self._on_stats_closed)
        self._stats.present()

    def _on_stats_closed(self, _window) -> bool:
        self._stats = None
        return False

    def _on_settings_closed(self, _window) -> bool:
        self._settings = None
        return False

    def _on_settings_changed(self, config: Config) -> None:
        self._apply_config(config)
        try:
            self._config_file.save(config)
        except OSError as error:
            notify(f"Could not save settings: {error}")

    def _preview_glow(self) -> None:
        if self._calibration is not None:
            return  # the glow is busy marking the calibration
        self.glow.style = self._settings.config.glow if self._settings else self.config.glow
        self.glow.show(0.6)
        self._preview_until = time.monotonic() + _PREVIEW_SECONDS
        GLib.timeout_add(int(_PREVIEW_SECONDS * 1000) + 50, self._end_preview)

    def _end_preview(self) -> bool:
        self._show_verdict()
        return False

    def _set_paused(self, paused: bool) -> None:
        if paused == self.paused:
            return
        self.paused = paused
        self._calibration = None
        self._reset_judge()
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
        calibration = self._calibration = Calibration(self.config.fps)
        if self._watcher:
            self._watcher.fps = self.config.fps
        self.glow.show(0.4, _CALIBRATION_COLOR)
        notify("Sit upright and hold still for a few seconds…")
        # Normally a sample ends the run; this covers a camera that never starts.
        GLib.timeout_add(
            int((calibration.duration + _CAMERA_START_SECONDS) * 1000),
            self._finish_calibration,
            calibration,
        )
        self._publish()

    def _finish_calibration(self, calibration: Calibration) -> bool:
        if self._calibration is not calibration:
            return False  # already finished, or cancelled by a pause
        self._calibration = None
        self.glow.hide()
        baseline = calibration.result()
        if calibration.started is None:
            notify(f"Calibration failed: no picture from the camera ({self.camera_status}).")
        elif baseline is None:
            notify("Calibration failed: could not see your head and both shoulders.")
        else:
            save_baseline(baseline)
            self.judge.baseline = baseline
            notify("Calibrated. This is now your good posture.")
        self._reset_judge()
        self._publish()
        return False

    # -- config --------------------------------------------------------------

    def _reload_config_if_changed(self) -> bool:
        if not self._config_file.changed():
            return True
        try:
            new = self._config_file.load()
        except (ConfigError, OSError) as error:
            notify(f"Config not applied: {error}")
            return True
        self._apply_config(new)
        if self._settings:
            # Its sliders now show old values; reopening picks up the new ones.
            self._settings.close()
        log.info("config reloaded")
        return True

    def _apply_config(self, new: Config) -> None:
        camera_changed = (new.device, new.fps) != (self.config.device, self.config.fps)
        self.config = new
        self.judge.limits, self.judge.timing = new.limits, new.timing
        self.glow.style = new.glow
        if self._tray:
            self._tray.warning_color = new.glow.color
        if camera_changed and not self.paused:
            self._stop_watching()
            self._start_watching()

    # -- status --------------------------------------------------------------

    def snapshot(self) -> dict:
        return status.snapshot(
            self.verdict,
            self.judge.baseline,
            self.judge.limits,
            camera=self.camera_status,
            paused=self.paused,
            calibrating=self._calibration is not None,
        ) | {"today": summary(self.history.today())}

    def _publish(self) -> None:
        snapshot = self.snapshot()
        self.history.record(snapshot["state"], time.monotonic(), cause=snapshot["cause"])
        snapshot["today"] = summary(self.history.today())  # now includes this moment
        reached = self._streak.update(
            snapshot["state"], time.monotonic(), self.config.praise_every * 60
        )
        if reached:
            notify(praise(reached))
        if self._tray:
            self._tray.update(snapshot["state"], status.headline(snapshot), snapshot["today"])
        if self._settings:
            self._settings.show_status(snapshot)
        if self._server:
            self._server.subscribers.publish(snapshot)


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
