"""Click-through edge glow on every monitor, drawn on a layer-shell surface."""

from __future__ import annotations

# gtk4-layer-shell has to be loaded before libwayland-client, which GTK pulls
# in, so this must come before any `gi` import in the process.
from ctypes import CDLL

try:
    CDLL("libgtk4-layer-shell.so.0")
except OSError:
    try:
        CDLL("libgtk4-layer-shell.so")
    except OSError:
        pass

import cairo
import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
gi.require_version("Gtk4LayerShell", "1.0")
from gi.repository import Gdk, GLib, Gtk, Gtk4LayerShell  # noqa: E402

from hyprposture.config import Glow as GlowStyle  # noqa: E402

_FRAME_MS = 16
_EASE = 0.07  # fraction of the remaining distance covered per frame
_STOPS = 12


def paint_glow(
    cr: cairo.Context,
    width: int,
    height: int,
    color: tuple[float, float, float],
    opacity: float,
    depth: float,
) -> None:
    """Paint a band along all four edges that fades towards the centre."""
    depth = min(depth, width / 2, height / 2)
    if opacity <= 0 or depth < 1:
        return
    r, g, b = color
    w, h, d = width, height, depth
    # Each edge is a mitred trapezoid, so the bands meet in the corners
    # without overlapping.
    edges = (
        ((0, 0, 0, d), ((0, 0), (w, 0), (w - d, d), (d, d))),
        ((0, h, 0, h - d), ((0, h), (w, h), (w - d, h - d), (d, h - d))),
        ((0, 0, d, 0), ((0, 0), (0, h), (d, h - d), (d, d))),
        ((w, 0, w - d, 0), ((w, 0), (w, h), (w - d, h - d), (w - d, d))),
    )
    cr.save()
    cr.set_antialias(cairo.ANTIALIAS_NONE)  # no visible seam on the mitres
    for line, corners in edges:
        gradient = cairo.LinearGradient(*line)
        for i in range(_STOPS + 1):
            t = i / _STOPS
            gradient.add_color_stop_rgba(t, r, g, b, opacity * (1 - t) ** 2.5)
        cr.move_to(*corners[0])
        for corner in corners[1:]:
            cr.line_to(*corner)
        cr.close_path()
        cr.set_source(gradient)
        cr.fill()
    cr.restore()


class Glow:
    """Shows, hides and animates the glow across all monitors."""

    def __init__(self, style: GlowStyle) -> None:
        if not Gtk4LayerShell.is_supported():
            raise RuntimeError(
                "the compositor does not support wlr-layer-shell "
                "(hyprposture needs Hyprland, Sway or another wlroots-style compositor)"
            )
        self.style = style
        self._color = style.color
        self._presence = 0.0  # 0 hidden .. 1 fully shown
        self._level = 0.0  # 0 gentle .. 1 strongest
        self._target_presence = 0.0
        self._target_level = 0.0
        self._timer = 0
        self._windows: list[Gtk.Window] = []

        css = Gtk.CssProvider()
        css.load_from_string("window.hyprposture { background: transparent; }")
        display = Gdk.Display.get_default()
        Gtk.StyleContext.add_provider_for_display(
            display, css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self._monitors = display.get_monitors()
        self._monitors.connect("items-changed", lambda *_: self._rebuild())
        self._rebuild()

    def show(self, level: float, color: tuple[float, float, float] | None = None) -> None:
        self._color = color or self.style.color
        self._target_level = min(max(level, 0.0), 1.0)
        if self._presence == 0.0:
            self._level = self._target_level  # fade in at the right size
        self._target_presence = 1.0
        self._animate()

    def hide(self) -> None:
        self._target_presence = 0.0
        self._animate()

    def _rebuild(self) -> None:
        for window in self._windows:
            window.destroy()
        self._windows = [
            self._make_window(self._monitors.get_item(i))
            for i in range(self._monitors.get_n_items())
        ]
        self._apply()

    def _make_window(self, monitor: Gdk.Monitor) -> Gtk.Window:
        window = Gtk.Window()
        window.add_css_class("hyprposture")
        window.set_decorated(False)
        area = Gtk.DrawingArea()
        area.set_draw_func(self._draw)
        window.set_child(area)

        Gtk4LayerShell.init_for_window(window)
        Gtk4LayerShell.set_namespace(window, "hyprposture")
        Gtk4LayerShell.set_layer(window, Gtk4LayerShell.Layer.OVERLAY)
        Gtk4LayerShell.set_monitor(window, monitor)
        Gtk4LayerShell.set_exclusive_zone(window, -1)
        Gtk4LayerShell.set_keyboard_mode(window, Gtk4LayerShell.KeyboardMode.NONE)
        for edge in (
            Gtk4LayerShell.Edge.TOP,
            Gtk4LayerShell.Edge.BOTTOM,
            Gtk4LayerShell.Edge.LEFT,
            Gtk4LayerShell.Edge.RIGHT,
        ):
            Gtk4LayerShell.set_anchor(window, edge, True)
        # An empty input region lets every click and scroll pass through.
        window.connect("realize", lambda w: w.get_surface().set_input_region(cairo.Region()))
        return window

    def _draw(self, _area, cr, width, height) -> None:
        opacity = self._presence * self.style.strength * (0.3 + 0.7 * self._level)
        depth = height * self.style.width * (0.6 + 0.4 * self._level)
        paint_glow(cr, width, height, self._color, opacity, depth)

    def _animate(self) -> None:
        if not self._timer:
            self._timer = GLib.timeout_add(_FRAME_MS, self._step)

    def _step(self) -> bool:
        self._presence = _approach(self._presence, self._target_presence)
        self._level = _approach(self._level, self._target_level)
        self._apply()
        if self._presence == self._target_presence and self._level == self._target_level:
            self._timer = 0
            return False
        return True

    def _apply(self) -> None:
        visible = self._presence > 0
        for window in self._windows:
            window.set_visible(visible)
            if visible:
                window.get_child().queue_draw()


def _approach(value: float, target: float) -> float:
    gap = target - value
    return target if abs(gap) < 0.005 else value + gap * _EASE
