"""Settings window: sliders for every limit, with live meters beside them."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from hyprposture.camera import list_cameras  # noqa: E402
from hyprposture.config import Config  # noqa: E402
from hyprposture.status import headline  # noqa: E402

_SAVE_DELAY_MS = 250
_TRACK_INSET = 12


def _percent(value: float) -> str:
    return f"{value * 100:.0f}%"


def _degrees(value: float) -> str:
    return f"{value:.1f}°"


def _seconds(value: float) -> str:
    return f"{value:.1f} s"


def _minutes(value: float) -> str:
    return f"{value:.0f} min"


# (key, title, explanation, slider max, slider step, formatter)
_CHECKS = (
    ("neck_drop", "Head sinking", "Rounded back, head dropping towards your shoulders",
     0.40, 0.01, _percent),
    ("lean_in", "Leaning in", "Head pushed towards the screen", 0.50, 0.01, _percent),
    ("tilt", "Leaning sideways", "Shoulders tipping to one side", 25.0, 0.5, _degrees),
)  # fmt: skip


class _Meter(Gtk.DrawingArea):
    """Current drift, drawn on the same scale as the limit slider above it.

    When the bar reaches the slider's knob, the limit is reached.
    """

    def __init__(self, top: float) -> None:
        super().__init__()
        self.top = top
        self.drift: float | None = None
        self.limit = 0.0
        self.set_content_height(6)
        self.set_hexpand(True)
        # Line up with the slider's track, which is inset by half a knob.
        self.set_margin_start(_TRACK_INSET)
        self.set_margin_end(_TRACK_INSET)
        self.set_draw_func(self._draw)

    def show(self, drift: float | None, limit: float) -> None:
        if (drift, limit) != (self.drift, self.limit):
            self.drift, self.limit = drift, limit
            self.queue_draw()

    def _draw(self, _area, cr, width, height) -> None:
        text = self.get_color()
        cr.set_source_rgba(text.red, text.green, text.blue, 0.12)
        cr.rectangle(0, 0, width, height)
        cr.fill()
        if self.drift is None:
            return
        if 0 < self.limit <= self.drift:
            cr.set_source_rgba(0.9, 0.2, 0.1, 1.0)
        else:
            cr.set_source_rgba(text.red, text.green, text.blue, 0.55)
        cr.rectangle(0, 0, width * min(max(self.drift, 0.0) / self.top, 1.0), height)
        cr.fill()


def drifts(status: dict) -> dict[str, float] | None:
    """Current drift per check in the limit's own unit, or None if unknown."""
    posture, baseline = status.get("posture"), status.get("baseline")
    if not posture or not baseline:
        return None
    return {
        "neck_drop": max(0.0, (baseline["neck"] - posture["neck"]) / baseline["neck"]),
        "lean_in": max(0.0, (posture["face"] - baseline["face"]) / baseline["face"]),
        "tilt": abs(posture["tilt"] - baseline["tilt"]),
    }


class SettingsWindow(Gtk.Window):
    """`on_change(config)` gets every edit; `on_command(name)` the button presses."""

    def __init__(
        self,
        config: Config,
        on_change: Callable[[Config], None],
        on_command: Callable[[str], None],
        on_glow_edit: Callable[[], None],
    ) -> None:
        super().__init__(title="hyprposture")
        self.config = config
        self._on_change = on_change
        self._on_command = on_command
        self._on_glow_edit = on_glow_edit
        self._pending = 0
        self._meters: dict[str, tuple[_Meter, Gtk.Label, Callable[[float], str]]] = {}
        self.set_default_size(520, 720)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        column.set_size_request(440, -1)
        column.set_halign(Gtk.Align.CENTER)
        for side in ("top", "bottom", "start", "end"):
            getattr(column, f"set_margin_{side}")(20)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(column)
        self.set_child(scroller)

        # -- state and the two things people do most ---------------------
        self._headline = Gtk.Label(xalign=0, wrap=True)
        self._headline.add_css_class("title-3")
        column.append(self._headline)
        self._today = Gtk.Label(xalign=0)
        self._today.add_css_class("dim-label")
        column.append(self._today)
        buttons = Gtk.Box(spacing=8)
        calibrate = Gtk.Button(label="Calibrate good posture")
        calibrate.add_css_class("suggested-action")
        calibrate.set_tooltip_text("Sit upright and hold still for about 5 seconds")
        calibrate.connect("clicked", lambda _b: on_command("calibrate"))
        self._pause = Gtk.Button(label="Pause")
        self._pause.set_tooltip_text("Pausing releases the webcam for other apps")
        self._pause.connect("clicked", lambda _b: on_command("toggle"))
        buttons.append(calibrate)
        buttons.append(self._pause)
        column.append(buttons)

        # -- the three checks ----------------------------------------------
        column.append(self._heading("How far you may drift"))
        hint = Gtk.Label(
            label="The bar under each slider is your drift right now. It turns red when "
            "it reaches the limit. Drag a limit to 0 to turn that check off.",
            xalign=0,
            wrap=True,
            max_width_chars=50,
        )
        hint.add_css_class("dim-label")
        column.append(hint)
        for key, title, explanation, top, step, fmt in _CHECKS:
            column.append(self._check_row(key, title, explanation, top, step, fmt))

        # -- timing ----------------------------------------------------------
        column.append(self._heading("Timing"))
        column.append(
            self._slider_row(
                "Warn after",
                "Seconds of bad posture before the glow appears",
                config.timing.delay,
                0,
                15,
                0.5,
                _seconds,
                lambda v: self._edit(timing=replace(self.config.timing, delay=v)),
            )  # fmt: skip
        )
        column.append(
            self._slider_row(
                "Clear after",
                "Seconds of good posture before the glow fades",
                config.timing.release,
                0,
                5,
                0.5,
                _seconds,
                lambda v: self._edit(timing=replace(self.config.timing, release=v)),
            )  # fmt: skip
        )

        # -- praise ----------------------------------------------------------
        column.append(self._heading("Praise"))
        column.append(
            self._slider_row(
                "Tell me I'm doing well every",
                "A notification each time you have sat well this long without a slouch. "
                "Drag to 0 to turn it off.",
                config.praise_every,
                0,
                60,
                1,
                _minutes,
                lambda v: self._edit(praise_every=v),
            )  # fmt: skip
        )

        # -- glow ------------------------------------------------------------
        column.append(self._heading("Glow"))
        column.append(
            self._slider_row(
                "Strength",
                "How visible the glow is",
                config.glow.strength,
                0.05,
                1,
                0.05,
                _percent,
                lambda v: self._edit_glow(strength=v),
            )  # fmt: skip
        )
        column.append(
            self._slider_row(
                "Width",
                "How far the glow reaches in from the screen edge",
                config.glow.width,
                0.01,
                0.2,
                0.005,
                lambda v: f"{v * 100:.1f}%",
                lambda v: self._edit_glow(width=v),
            )  # fmt: skip
        )
        color_row = Gtk.Box(spacing=12)
        color_row.append(Gtk.Label(label="Colour", xalign=0, hexpand=True))
        color = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(with_alpha=False))
        rgba = Gdk.RGBA()
        rgba.red, rgba.green, rgba.blue, rgba.alpha = (*config.glow.color, 1.0)
        color.set_rgba(rgba)
        color.connect(
            "notify::rgba",
            lambda button, _p: self._edit_glow(
                color=(button.get_rgba().red, button.get_rgba().green, button.get_rgba().blue)
            ),
        )
        color_row.append(color)
        column.append(color_row)

        # -- camera ----------------------------------------------------------
        cameras = list_cameras()
        if config.device not in [path for path, _ in cameras]:
            cameras.append((config.device, "not connected"))
        if len(cameras) > 1:
            column.append(self._heading("Camera"))
            picker = Gtk.DropDown.new_from_strings([f"{name} ({path})" for path, name in cameras])
            picker.set_selected([path for path, _ in cameras].index(config.device))
            picker.connect(
                "notify::selected",
                lambda dropdown, _p: self._edit(device=cameras[dropdown.get_selected()][0]),
            )
            column.append(picker)

    # -- live updates from the daemon ----------------------------------------

    def show_status(self, status: dict) -> None:
        self._headline.set_label(headline(status))
        self._today.set_label(status.get("today", ""))
        self._pause.set_label("Resume" if status["state"] == "paused" else "Pause")
        now = drifts(status) if status["state"] in ("good", "slouching") else None
        for key, (meter, label, fmt) in self._meters.items():
            meter.show(now[key] if now else None, status["limits"][key])
            label.set_label(f"now {fmt(now[key])}" if now else "")

    # -- building blocks -------------------------------------------------------

    @staticmethod
    def _heading(text: str) -> Gtk.Label:
        label = Gtk.Label(label=text, xalign=0)
        label.add_css_class("heading")
        label.set_margin_top(14)
        return label

    def _slider_row(self, title, explanation, value, low, high, step, fmt, on_value) -> Gtk.Box:
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        top = Gtk.Box(spacing=12)
        name = Gtk.Label(label=title, xalign=0, hexpand=True)
        name.set_tooltip_text(explanation)
        shown = Gtk.Label(label=fmt(value) if value > 0 or low > 0 else "off", xalign=1)
        shown.add_css_class("numeric")
        top.append(name)
        top.append(shown)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, low, high, step)
        scale.set_value(value)
        scale.set_tooltip_text(explanation)

        def changed(widget) -> None:
            current = round(widget.get_value() / step) * step
            shown.set_label(fmt(current) if current > 0 or low > 0 else "off")
            on_value(round(current, 4))

        scale.connect("value-changed", changed)
        row.append(top)
        row.append(scale)
        return row

    def _check_row(self, key, title, explanation, top, step, fmt) -> Gtk.Box:
        def set_limit(value: float) -> None:
            self._edit(limits=replace(self.config.limits, **{key: value}))

        value = getattr(self.config.limits, key)
        row = self._slider_row(title, explanation, value, 0, top, step, fmt, set_limit)
        header = row.get_first_child()
        limit_label = header.get_last_child()
        if value <= 0:
            limit_label.set_label("off")
        now = Gtk.Label(xalign=1)
        now.add_css_class("dim-label")
        now.add_css_class("numeric")
        header.insert_child_after(now, header.get_first_child())
        header.insert_child_after(Gtk.Label(label="limit"), now)
        meter = _Meter(top)
        row.append(meter)
        self._meters[key] = (meter, now, fmt)
        return row

    # -- edits -----------------------------------------------------------------

    def _edit_glow(self, **changes) -> None:
        self._edit(glow=replace(self.config.glow, **changes))
        self._on_glow_edit()

    def _edit(self, **changes) -> None:
        self.config = replace(self.config, **changes)
        # Dragging a slider fires many times; apply once it settles.
        if self._pending:
            GLib.source_remove(self._pending)
        self._pending = GLib.timeout_add(_SAVE_DELAY_MS, self._flush)

    def _flush(self) -> bool:
        self._pending = 0
        self._on_change(self.config)
        return False
