"""System tray icon (StatusNotifierItem) with a small menu (DBusMenu)."""

from __future__ import annotations

import logging
import math
import os
from collections.abc import Callable

import cairo
from gi.repository import Gio, GLib

log = logging.getLogger(__name__)

_ITEM_PATH = "/StatusNotifierItem"
_MENU_PATH = "/Menu"
_ITEM_IFACE = "org.kde.StatusNotifierItem"
_MENU_IFACE = "com.canonical.dbusmenu"
_WATCHER = "org.kde.StatusNotifierWatcher"

_ITEM_XML = """
<node><interface name="org.kde.StatusNotifierItem">
  <property name="Category" type="s" access="read"/>
  <property name="Id" type="s" access="read"/>
  <property name="Title" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconName" type="s" access="read"/>
  <property name="IconPixmap" type="a(iiay)" access="read"/>
  <property name="AttentionIconName" type="s" access="read"/>
  <property name="AttentionIconPixmap" type="a(iiay)" access="read"/>
  <property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
  <property name="ItemIsMenu" type="b" access="read"/>
  <property name="Menu" type="o" access="read"/>
  <method name="Activate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="SecondaryActivate"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="ContextMenu"><arg type="i" direction="in"/><arg type="i" direction="in"/></method>
  <method name="Scroll"><arg type="i" direction="in"/><arg type="s" direction="in"/></method>
  <signal name="NewIcon"/>
  <signal name="NewAttentionIcon"/>
  <signal name="NewToolTip"/>
  <signal name="NewTitle"/>
  <signal name="NewStatus"><arg type="s"/></signal>
</interface></node>
"""

_MENU_XML = """
<node><interface name="com.canonical.dbusmenu">
  <property name="Version" type="u" access="read"/>
  <property name="TextDirection" type="s" access="read"/>
  <property name="Status" type="s" access="read"/>
  <property name="IconThemePath" type="as" access="read"/>
  <method name="GetLayout">
    <arg type="i" direction="in"/><arg type="i" direction="in"/><arg type="as" direction="in"/>
    <arg type="u" direction="out"/><arg type="(ia{sv}av)" direction="out"/>
  </method>
  <method name="GetGroupProperties">
    <arg type="ai" direction="in"/><arg type="as" direction="in"/>
    <arg type="a(ia{sv})" direction="out"/>
  </method>
  <method name="GetProperty">
    <arg type="i" direction="in"/><arg type="s" direction="in"/><arg type="v" direction="out"/>
  </method>
  <method name="Event">
    <arg type="i" direction="in"/><arg type="s" direction="in"/>
    <arg type="v" direction="in"/><arg type="u" direction="in"/>
  </method>
  <method name="EventGroup">
    <arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/>
  </method>
  <method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
  <method name="AboutToShowGroup">
    <arg type="ai" direction="in"/><arg type="ai" direction="out"/><arg type="ai" direction="out"/>
  </method>
  <signal name="ItemsPropertiesUpdated"><arg type="a(ia{sv})"/><arg type="a(ias)"/></signal>
  <signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal>
  <signal name="ItemActivationRequested"><arg type="i"/><arg type="u"/></signal>
</interface></node>
"""

# Menu item ids.
_STATUS, _TOGGLE, _CALIBRATE, _SETTINGS, _QUIT, _STATS = 1, 2, 3, 4, 5, 6
_ACTIONS = {
    _TOGGLE: "toggle",
    _CALIBRATE: "calibrate",
    _STATS: "stats-window",
    _SETTINGS: "settings",
    _QUIT: "quit",
}


def icon_color(
    state: str, warning: tuple[float, float, float]
) -> tuple[float, float, float, float]:
    if state == "slouching":
        return (*warning, 1.0)
    if state in ("uncalibrated", "no-camera", "obscured"):
        return (0.96, 0.72, 0.2, 1.0)
    if state in ("paused", "away"):
        return (0.9, 0.9, 0.9, 0.4)
    return (0.9, 0.9, 0.9, 1.0)


def render_icon(size: int, color: tuple[float, float, float, float]) -> bytes:
    """A head-and-shoulders figure as ARGB32 bytes in network byte order."""
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, size, size)
    cr = cairo.Context(surface)
    cr.scale(size, size)
    cr.set_source_rgb(*color[:3])
    cr.arc(0.5, 0.3, 0.19, 0, 2 * math.pi)  # head
    cr.fill()
    cr.move_to(0.12, 0.92)  # shoulders
    cr.curve_to(0.12, 0.62, 0.3, 0.56, 0.5, 0.56)
    cr.curve_to(0.7, 0.56, 0.88, 0.62, 0.88, 0.92)
    cr.close_path()
    cr.fill()
    surface.flush()

    # Cairo stores premultiplied native-endian pixels (BGRA on little-endian);
    # the tray wants plain A, R, G, B bytes.
    out = bytearray(size * size * 4)
    data, stride = surface.get_data(), surface.get_stride()
    for y in range(size):
        row = data[y * stride : y * stride + size * 4]
        for x in range(size):
            coverage = row[x * 4 + 3]  # the shape was drawn opaque
            i = (y * size + x) * 4
            if coverage:
                out[i] = round(coverage * color[3])
                out[i + 1] = round(color[0] * 255)
                out[i + 2] = round(color[1] * 255)
                out[i + 3] = round(color[2] * 255)
    return bytes(out)


class Tray:
    """`on_action` receives "toggle", "calibrate", "settings" or "quit"."""

    def __init__(
        self, on_action: Callable[[str], None], warning_color: tuple[float, float, float]
    ) -> None:
        self._on_action = on_action
        self.warning_color = warning_color
        self._state = "no-camera"
        self._label = "Starting…"
        self._detail = ""
        self._pixmap_key = None
        self._pixmap = None
        self._revision = 1
        self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self._name = f"org.kde.StatusNotifierItem-{os.getpid()}-1"

        item = Gio.DBusNodeInfo.new_for_xml(_ITEM_XML).interfaces[0]
        menu = Gio.DBusNodeInfo.new_for_xml(_MENU_XML).interfaces[0]
        self._bus.register_object(_ITEM_PATH, item, self._item_call, self._item_property, None)
        self._bus.register_object(_MENU_PATH, menu, self._menu_call, self._menu_property, None)
        Gio.bus_own_name_on_connection(
            self._bus, self._name, Gio.BusNameOwnerFlags.NONE, None, None
        )
        # Register now and again whenever the bar (the tray host) restarts.
        Gio.bus_watch_name_on_connection(
            self._bus, _WATCHER, Gio.BusNameWatcherFlags.NONE, self._register, None
        )

    def update(self, state: str, label: str, detail: str = "") -> None:
        """Show a new state. `label` words it for the tooltip and menu;
        `detail` is a second menu line (today's totals)."""
        changed = (state, label) != (self._state, self._label)
        if not changed and detail == self._detail:
            return
        self._state, self._label, self._detail = state, label, detail
        if changed:
            for signal in ("NewIcon", "NewAttentionIcon", "NewToolTip"):
                self._bus.emit_signal(None, _ITEM_PATH, _ITEM_IFACE, signal, None)
            status = "NeedsAttention" if state == "slouching" else "Active"
            self._bus.emit_signal(
                None, _ITEM_PATH, _ITEM_IFACE, "NewStatus", GLib.Variant("(s)", (status,))
            )
        self._revision += 1
        self._bus.emit_signal(
            None,
            _MENU_PATH,
            _MENU_IFACE,
            "LayoutUpdated",
            GLib.Variant("(ui)", (self._revision, 0)),
        )

    def _register(self, *_args) -> None:
        self._bus.call(
            _WATCHER,
            "/StatusNotifierWatcher",
            _WATCHER,
            "RegisterStatusNotifierItem",
            GLib.Variant("(s)", (self._name,)),
            None,
            Gio.DBusCallFlags.NONE,
            -1,
            None,
            None,
            None,
        )

    # -- the icon ------------------------------------------------------------

    def _pixmaps(self) -> GLib.Variant:
        # Rendering is slow in Python and the tray asks often, so keep the result.
        key = (self._state, self.warning_color)
        if key != self._pixmap_key:
            color = icon_color(*key)
            icons = [(size, size, render_icon(size, color)) for size in (24, 48)]
            self._pixmap_key, self._pixmap = key, GLib.Variant("a(iiay)", icons)
        return self._pixmap

    def _item_property(self, _bus, _sender, _path, _iface, name):
        slouching = self._state == "slouching"
        if name in ("IconPixmap", "AttentionIconPixmap"):
            return self._pixmaps()
        if name == "ToolTip":
            return GLib.Variant("(sa(iiay)ss)", ("", [], "hyprposture", self._label))
        if name == "Status":
            return GLib.Variant("s", "NeedsAttention" if slouching else "Active")
        return {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", "hyprposture"),
            "Title": GLib.Variant("s", "hyprposture"),
            "IconName": GLib.Variant("s", ""),
            "AttentionIconName": GLib.Variant("s", ""),
            "ItemIsMenu": GLib.Variant("b", False),
            "Menu": GLib.Variant("o", _MENU_PATH),
        }.get(name)

    def _item_call(self, _bus, _sender, _path, _iface, method, _params, invocation) -> None:
        invocation.return_value(None)
        if method == "Activate":
            self._on_action("toggle")
        elif method == "SecondaryActivate":
            self._on_action("calibrate")

    # -- the menu ------------------------------------------------------------

    def _items(self) -> list[tuple[int, dict]]:
        text = lambda label: {"label": GLib.Variant("s", label)}  # noqa: E731
        separator = {"type": GLib.Variant("s", "separator")}
        status = text(self._label)
        status["enabled"] = GLib.Variant("b", False)
        detail = text(self._detail)
        detail["enabled"] = GLib.Variant("b", False)
        return [
            (_STATUS, status),
            *([(12, detail)] if self._detail else []),
            (10, separator),
            (_TOGGLE, text("Resume" if self._state == "paused" else "Pause (frees the webcam)")),
            (_CALIBRATE, text("Calibrate good posture")),
            (_STATS, text("Statistics…")),
            (_SETTINGS, text("Settings…")),
            (11, separator),
            (_QUIT, text("Quit")),
        ]

    def _menu_property(self, _bus, _sender, _path, _iface, name):
        return {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", []),
        }.get(name)

    def _menu_call(self, _bus, _sender, _path, _iface, method, params, invocation) -> None:
        items = self._items()
        if method == "GetLayout":
            children = [GLib.Variant("(ia{sv}av)", (i, props, [])) for i, props in items]
            root = (0, {"children-display": GLib.Variant("s", "submenu")}, children)
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (self._revision, root)))
        elif method == "GetGroupProperties":
            wanted = set(params.unpack()[0])
            found = [(i, props) for i, props in items if not wanted or i in wanted]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (found,)))
        elif method == "GetProperty":
            item_id, name = params.unpack()
            value = dict(items).get(item_id, {}).get(name, GLib.Variant("s", ""))
            invocation.return_value(GLib.Variant("(v)", (value,)))
        elif method == "Event":
            item_id, event, _data, _time = params.unpack()
            invocation.return_value(None)
            self._clicked(item_id, event)
        elif method == "EventGroup":
            invocation.return_value(GLib.Variant("(ai)", ([],)))
            for item_id, event, _data, _time in params.unpack()[0]:
                self._clicked(item_id, event)
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
        else:
            invocation.return_value(None)

    def _clicked(self, item_id: int, event: str) -> None:
        if event == "clicked" and item_id in _ACTIONS:
            self._on_action(_ACTIONS[item_id])
