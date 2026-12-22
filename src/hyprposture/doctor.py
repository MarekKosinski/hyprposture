"""`hyprposture doctor`: check that everything hyprposture needs is in place."""

from __future__ import annotations

import importlib
import os
from collections.abc import Callable, Iterator

from hyprposture import ipc
from hyprposture.camera import list_cameras
from hyprposture.config import ConfigError, ConfigFile, load_baseline, model_dir, socket_path

Check = tuple[bool, str, str]  # (passed, what was checked, how to fix it)


def _imports(module: str, fix: str) -> Check:
    try:
        importlib.import_module(module)
        return True, f"Python module {module}", ""
    except Exception as error:  # ImportError, or a broken native library
        return False, f"Python module {module}: {error}", fix


def _layer_shell() -> Check:
    name = "Compositor supports layer-shell overlays"
    if not os.environ.get("WAYLAND_DISPLAY"):
        return False, name, "Run inside a Wayland session (Hyprland, Sway, …)."
    try:
        from hyprposture import overlay  # noqa: F401  # isort: skip  (loads layer-shell first)
        from gi.repository import Gtk, Gtk4LayerShell

        Gtk.init()
        supported = Gtk4LayerShell.is_supported()
    except Exception as error:
        return False, f"{name}: {error}", "Install gtk4 and gtk4-layer-shell."
    return supported, name, "Use a wlroots-style compositor such as Hyprland or Sway."


def _camera() -> Check:
    try:
        device = ConfigFile().load().device
    except (ConfigError, OSError):
        device = "/dev/video0"
    cameras = dict(list_cameras())
    if device in cameras:
        return True, f"Camera {device} ({cameras[device]})", ""
    found = ", ".join(cameras) or "none"
    return (
        False,
        f"Camera {device} not found (connected: {found})",
        ("Plug in the webcam, or pick another one in `hyprposture settings`."),
    )


def _config() -> Check:
    try:
        ConfigFile().load()
        return True, "Config file is valid", ""
    except (ConfigError, OSError) as error:
        return False, f"Config file: {error}", "Fix or delete ~/.config/hyprposture/config.toml."


def _tray() -> Check:
    name = "A system tray is running"
    try:
        from gi.repository import Gio, GLib

        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = bus.call_sync(
            "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
            "NameHasOwner", GLib.Variant("(s)", ("org.kde.StatusNotifierWatcher",)),
            None, Gio.DBusCallFlags.NONE, 1000, None,
        )  # fmt: skip
        return reply.unpack()[0], name, "Optional: add a tray to your bar to get the icon."
    except Exception as error:
        return False, f"{name}: {error}", "Optional: the tray icon needs a D-Bus session."


CHECKS: tuple[Callable[[], Check], ...] = (
    lambda: _imports("mediapipe", "Reinstall hyprposture (pipx reinstall hyprposture)."),
    lambda: _imports("cv2", "Reinstall hyprposture (pipx reinstall hyprposture)."),
    lambda: _imports("gi", "Install python-gobject and use pipx --system-site-packages."),
    lambda: _imports("cairo", "Install python-cairo."),
    _layer_shell,
    _config,
    _camera,
    lambda: (
        (model_dir() / "pose_landmarker_lite.task").exists(),
        "Pose model is downloaded",
        "It downloads on first start; check your internet connection.",
    ),
    lambda: (
        load_baseline() is not None,
        "Good posture is calibrated",
        "Sit upright and run `hyprposture calibrate`.",
    ),
    _tray,
    lambda: (
        ipc.is_served(socket_path()),
        "hyprposture is running",
        "Start it with `hyprposture`.",
    ),
)


def report(results: Iterator[Check]) -> tuple[str, bool]:
    """Text for the terminal, and whether every check passed."""
    lines, healthy = [], True
    for passed, what, fix in results:
        lines.append(f"{'✓' if passed else '✗'} {what}")
        if not passed:
            healthy = False
            lines.append(f"    → {fix}")
    return "\n".join(lines), healthy


def run() -> int:
    text, healthy = report(check() for check in CHECKS)
    print(text)
    return 0 if healthy else 1
