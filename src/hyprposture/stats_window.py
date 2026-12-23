"""Statistics window: headline figures, and charts of today by the hour or of past periods."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import date

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import GLib, Gtk, PangoCairo  # noqa: E402

from hyprposture.history import Day, duration, run_length, since, timeline  # noqa: E402

_REFRESH_SECONDS = 60
_CAUSES = {"neck": "head sinking", "lean": "leaning in", "tilt": "leaning sideways"}
# (key, button label, how many periods to show)
_VIEWS = (
    ("hour", "Today", 24),
    ("day", "Days", 30),
    ("week", "Weeks", 26),
    ("month", "Months", 24),
    ("year", "Years", 10),
)
# One series, so one hue: the same blue stepped for dark and light surfaces.
_BAR_DARK, _BAR_LIGHT = (0.20, 0.55, 0.93), (0.145, 0.49, 0.88)
_BAR_MAX_WIDTH = 24
_BAR_GAP = 2
_BAR_RADIUS = 4


def period_name(start: date, by: str, long: bool = False) -> str:
    """How a period is written on the axis (short) or in a tooltip (long)."""
    if by == "year":
        return str(start.year)
    if by == "month":
        # January carries the year so a two-year axis stays readable.
        return start.strftime("%B %Y" if long else "%b %y" if start.month == 1 else "%b")
    if by == "week":
        week = start.isocalendar().week
        return f"Week {week}, from {start.day} {start:%b %Y}" if long else f"W{week}"
    return f"{start:%a} {start.day} {start:%b %Y}" if long else f"{start.day} {start:%b}"


def describe_period(start: date, by: str, day: Day | None) -> str:
    """Tooltip text for one bar."""
    return describe(period_name(start, by, long=True), day)


def describe_hour(hour: int, day: Day | None) -> str:
    """Tooltip text for one hour of today."""
    return describe(f"{hour:02d}:00 to {hour + 1:02d}:00", day)


def describe(name: str, day: Day | None) -> str:
    if day is None or day.upright is None:
        return f"{name}\nNothing recorded"
    slouches = "1 slouch" if day.slouches == 1 else f"{day.slouches} slouches"
    lines = [name, f"{day.upright * 100:.0f}% upright over {duration(day.watched)}", slouches]
    if day.slouches_per_hour is not None:
        lines[-1] += f" ({day.slouches_per_hour:.1f} per hour)"
    if day.main_cause:
        lines.append(f"Mostly {_CAUSES[day.main_cause]}")
    if day.best > 0:
        lines.append(f"Longest run without a slouch: {run_length(day.best)}")
    return "\n".join(lines)


def nice_top(value: float) -> float:
    """A round axis maximum at or above `value` (1, 2, 5, 10, 20, 50, …)."""
    if value <= 0:
        return 1.0
    magnitude = 10 ** math.floor(math.log10(value))
    for step in (1, 2, 5, 10):
        if value <= step * magnitude:
            return step * magnitude
    return 10 * magnitude


class ColumnChart(Gtk.DrawingArea):
    """Thin columns over time, with a tooltip per column."""

    def __init__(self, format_value: Callable[[float], str], top: float | None = None) -> None:
        super().__init__()
        self._format = format_value
        self._fixed_top = top
        self._labels: list[str] = []
        self._tooltips: list[str] = []
        self._values: list[float | None] = []
        self._hover: int | None = None
        self._slots: tuple[float, float] = (0.0, 1.0)  # left edge and width of a column slot
        self.set_content_height(180)
        self.set_hexpand(True)
        self.set_draw_func(self._draw)
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self._on_tooltip)
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, _y: self._set_hover(self._index_at(x)))
        motion.connect("leave", lambda _c: self._set_hover(None))
        self.add_controller(motion)

    def set_scale(self, format_value: Callable[[float], str], top: float | None = None) -> None:
        self._format, self._fixed_top = format_value, top

    def set_data(self, labels: list[str], tooltips: list[str], values: list[float | None]) -> None:
        self._labels, self._tooltips, self._values = labels, tooltips, values
        self._hover = None
        self.queue_draw()

    # -- hover -----------------------------------------------------------------

    def _index_at(self, x: float) -> int | None:
        left, slot = self._slots
        index = int((x - left) // slot) if slot > 0 else -1
        return index if 0 <= index < len(self._values) else None

    def _set_hover(self, index: int | None) -> None:
        if index != self._hover:
            self._hover = index
            self.queue_draw()

    def _on_tooltip(self, _widget, x, _y, _keyboard, tooltip) -> bool:
        index = self._index_at(x)
        if index is None:
            return False
        tooltip.set_text(self._tooltips[index])
        return True

    # -- drawing ---------------------------------------------------------------

    def _text(self, cr, text: str, x: float, y: float, align: float, alpha: float) -> None:
        layout = PangoCairo.create_layout(cr)
        font = self.get_pango_context().get_font_description().copy()
        font.set_size(int(font.get_size() * 0.85))
        layout.set_font_description(font)
        layout.set_text(text)
        width, _height = layout.get_pixel_size()
        ink = self.get_color()
        cr.set_source_rgba(ink.red, ink.green, ink.blue, alpha)
        cr.move_to(x - width * align, y)
        PangoCairo.show_layout(cr, layout)

    def _draw(self, _area, cr, width, height) -> None:
        ink = self.get_color()
        dark_surface = (ink.red + ink.green + ink.blue) / 3 > 0.5
        bar = _BAR_DARK if dark_surface else _BAR_LIGHT
        values = self._values
        known = [v for v in values if v is not None]
        top = self._fixed_top or nice_top(max(known, default=0))

        axis_width, label_height, headroom = 56, 26, 10
        plot_left, plot_right = axis_width, width - 20
        plot_top, plot_bottom = headroom, height - label_height
        plot_height = plot_bottom - plot_top

        # Recessive gridlines with their values, the baseline a little stronger.
        for fraction in (0.0, 0.5, 1.0):
            y = round(plot_bottom - plot_height * fraction) + 0.5
            cr.set_source_rgba(ink.red, ink.green, ink.blue, 0.28 if fraction == 0 else 0.12)
            cr.set_line_width(1)
            cr.move_to(plot_left, y)
            cr.line_to(plot_right, y)
            cr.stroke()
            self._text(cr, self._format(top * fraction), plot_left - 6, y - 8, 1.0, 0.6)

        if not values:
            return
        slot = (plot_right - plot_left) / len(values)
        self._slots = (plot_left, slot)
        thickness = max(1.0, min(_BAR_MAX_WIDTH, slot - _BAR_GAP))
        for index, value in enumerate(values):
            centre = plot_left + slot * (index + 0.5)
            if index == self._hover:
                cr.set_source_rgba(ink.red, ink.green, ink.blue, 0.07)
                cr.rectangle(plot_left + slot * index, plot_top, slot, plot_height)
                cr.fill()
            if value is None:
                continue
            bar_height = max(2.0, plot_height * min(value / top, 1.0))
            x, y = centre - thickness / 2, plot_bottom - bar_height
            radius = min(_BAR_RADIUS, thickness / 2, bar_height)
            cr.new_path()  # rounded at the data end, square on the baseline
            cr.move_to(x, plot_bottom)
            cr.line_to(x, y + radius)
            cr.arc(x + radius, y + radius, radius, math.pi, 1.5 * math.pi)
            cr.arc(x + thickness - radius, y + radius, radius, 1.5 * math.pi, 2 * math.pi)
            cr.line_to(x + thickness, plot_bottom)
            cr.close_path()
            cr.set_source_rgba(*bar, 1.0 if index == self._hover or self._hover is None else 0.75)
            cr.fill()

        # Label only as many periods as fit, always including the latest.
        every = max(1, math.ceil(len(values) / max(1, (plot_right - plot_left) // 64)))
        for index in range(len(values) - 1, -1, -every):
            centre = plot_left + slot * (index + 0.5)
            self._text(cr, self._labels[index], centre, plot_bottom + 4, 0.5, 0.6)


class StatsWindow(Gtk.Window):
    """`get_days()` returns the history as {iso date: totals} and `get_hours()`
    today as {"09": totals}; both are re-read every minute."""

    def __init__(
        self,
        get_days: Callable[[], dict[str, dict]],
        get_hours: Callable[[], dict[str, dict]] = dict,
    ) -> None:
        super().__init__(title="hyprposture statistics")
        self._get_days = get_days
        self._get_hours = get_hours
        self._by, self._count = "day", 30
        self.set_default_size(760, 640)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        column.set_size_request(520, -1)
        for side in ("top", "bottom", "start", "end"):
            getattr(column, f"set_margin_{side}")(20)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(column)
        self.set_child(scroller)

        # Headline figures.
        tiles = Gtk.Box(spacing=12, homogeneous=True)
        self._tiles: list[tuple[int, Gtk.Label, Gtk.Label]] = []
        for title, span in (
            ("Today", 1),
            ("Last 7 days", 7),
            ("Last 30 days", 30),
            ("All time", 0),
        ):
            tile = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            tile.add_css_class("card")
            for side in ("top", "bottom", "start", "end"):
                getattr(tile, f"set_margin_{side}")(0)
            heading = Gtk.Label(label=title, xalign=0)
            heading.add_css_class("dim-label")
            figure = Gtk.Label(xalign=0)
            figure.add_css_class("title-1")
            detail = Gtk.Label(xalign=0)
            detail.add_css_class("dim-label")
            for child in (heading, figure, detail):
                child.set_margin_start(12)
                child.set_margin_end(12)
                tile.append(child)
            heading.set_margin_top(10)
            detail.set_margin_bottom(10)
            tiles.append(tile)
            self._tiles.append((span, figure, detail))
        column.append(tiles)

        # One row of filters above the charts.
        switch = Gtk.Box()
        switch.add_css_class("linked")
        switch.set_margin_top(10)
        first = None
        for by, label, count in _VIEWS:
            button = Gtk.ToggleButton(label=label)
            if first is None:
                first = button
            else:
                button.set_group(first)
            button.set_active(by == self._by)
            button.connect("toggled", self._on_view, by, count)
            switch.append(button)
        column.append(switch)

        self._upright = ColumnChart(lambda v: f"{v * 100:.0f}%", top=1.0)
        self._rate = ColumnChart(lambda v: f"{v:g}")
        self._watched = ColumnChart(lambda v: f"{v:g} h")
        self._best = ColumnChart(lambda v: f"{v:g}")
        for title, chart in (
            ("Time upright", self._upright),
            ("Slouches per hour", self._rate),
            ("Longest run without a slouch, minutes", self._best),
            ("Hours watched", self._watched),
        ):
            heading = Gtk.Label(label=title, xalign=0)
            heading.add_css_class("heading")
            heading.set_margin_top(12)
            column.append(heading)
            column.append(chart)
        self._watched_heading = heading

        self._timer = GLib.timeout_add_seconds(_REFRESH_SECONDS, self._refresh)
        self.connect("close-request", self._on_close)
        self._refresh()

    def _on_view(self, button, by: str, count: int) -> None:
        if button.get_active():
            self._by, self._count = by, count
            self._refresh()

    def _on_close(self, _window) -> bool:
        GLib.source_remove(self._timer)
        return False

    def _refresh(self) -> bool:
        days = self._get_days()
        for span, figure, detail in self._tiles:
            total = since(days, span) if span else since(days, 100_000)
            if total.upright is None:
                figure.set_label("–")
                detail.set_label("nothing recorded")
            else:
                figure.set_label(f"{total.upright * 100:.0f}%")
                detail.set_label(f"upright over {duration(total.watched)}")

        if self._by == "hour":
            hours = {int(hour): Day(**value) for hour, value in self._get_hours().items()}
            totals = [hours.get(hour) for hour in range(24)]
            labels = [f"{hour:02d}" for hour in range(24)]
            tips = [describe_hour(hour, day) for hour, day in enumerate(totals)]
            # Within one hour, minutes read better than fractions of an hour.
            self._watched_heading.set_label("Minutes watched")
            self._watched.set_scale(lambda v: f"{v:g}", top=60.0)
            per_unit = 60
        else:
            periods = timeline(days, self._by, self._count)
            totals = [day for _, day in periods]
            labels = [period_name(start, self._by) for start, _ in periods]
            tips = [describe_period(start, self._by, day) for start, day in periods]
            self._watched_heading.set_label("Hours watched")
            self._watched.set_scale(lambda v: f"{v:g} h")
            per_unit = 3600
        recorded = [day if day and day.upright is not None else None for day in totals]
        self._upright.set_data(labels, tips, [d.upright if d else None for d in recorded])
        self._rate.set_data(labels, tips, [d.slouches_per_hour if d else None for d in recorded])
        self._best.set_data(
            labels, tips, [d.best / 60 if d and d.best > 0 else None for d in recorded]
        )
        self._watched.set_data(
            labels, tips, [d.watched / per_unit if d else None for d in recorded]
        )
        return True
