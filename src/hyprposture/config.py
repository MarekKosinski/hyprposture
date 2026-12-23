"""Configuration file and saved baseline."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from hyprposture.judge import Limits, Timing
from hyprposture.metrics import Posture


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Glow:
    color: tuple[float, float, float] = (0xE6 / 255, 0x33 / 255, 0x1A / 255)
    strength: float = 0.5
    width: float = 0.06


@dataclass(frozen=True)
class Config:
    device: str = "/dev/video0"
    fps: float = 5.0
    limits: Limits = field(default_factory=Limits)
    timing: Timing = field(default_factory=Timing)
    glow: Glow = field(default_factory=Glow)
    praise_every: float = 5.0  # minutes of unbroken good posture per notification; 0 = off


def render_config(config: Config) -> str:
    """The config file text for these settings, with the explanatory comments."""

    def line(key: str, value: object, comment: str = "") -> str:
        text = f'"{value}"' if isinstance(value, str) else f"{value:g}"
        entry = f"{key} = {text}"
        return f"{entry:<24}# {comment}" if comment else entry

    red, green, blue = (round(channel * 255) for channel in config.glow.color)
    limits, timing, glow = config.limits, config.timing, config.glow
    return "\n".join(
        [
            "# hyprposture configuration. Changes are picked up while it runs.",
            "# The settings window rewrites this file, so comments you add are not kept.",
            "",
            "[camera]",
            line("device", config.device),
            line("fps", config.fps, "measurements per second"),
            "",
            "[detection]",
            "# How far you may drift from your calibrated posture. Set a check to 0 to",
            "# turn it off. `hyprposture settings` shows your live numbers.",
            line("neck_drop", limits.neck_drop, "head sinking towards the shoulders (0.12 = 12%)"),
            line("lean_in", limits.lean_in, "head moving towards the screen (0.15 = 15%)"),
            line("tilt", limits.tilt, "shoulders tipping sideways, in degrees"),
            line("delay", timing.delay, "seconds of bad posture before the glow appears"),
            line("release", timing.release, "seconds of good posture before it fades"),
            "",
            "[glow]",
            line("color", f"#{red:02x}{green:02x}{blue:02x}"),
            line("strength", glow.strength, "0..1, how visible the glow is"),
            line("width", glow.width, "glow depth as a fraction of the screen height"),
            "",
            "[praise]",
            "# A notification each time you have sat well this long without a slouch.",
            line("every", config.praise_every, "minutes; 0 turns it off"),
            "",
        ]
    )


class ConfigFile:
    """The config file on disk, and whether someone else has edited it."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config_path()
        self._seen = 0.0

    def load(self) -> Config:
        """Read the file, creating it with defaults on first run."""
        if not self.path.exists():
            self.save(Config())
        self._seen = self._mtime()
        return parse_config(self.path.read_text())

    def save(self, config: Config) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(render_config(config))
        self._seen = self._mtime()

    def changed(self) -> bool:
        """Whether the file was modified since we last loaded or saved it."""
        return self._mtime() != self._seen

    def _mtime(self) -> float:
        try:
            return self.path.stat().st_mtime_ns
        except OSError:
            return 0.0


def config_path() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / "hyprposture" / "config.toml"


def baseline_path() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    return Path(base) / "hyprposture" / "baseline.toml"


def model_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share"
    return Path(base) / "hyprposture"


def socket_path() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/hyprposture-{os.getuid()}"
    return Path(base) / "hyprposture.sock"


def parse_color(text: str) -> tuple[float, float, float]:
    value = text.strip().lstrip("#")
    if len(value) != 6:
        raise ConfigError(f"glow.color must look like #rrggbb, got {text!r}")
    try:
        return tuple(int(value[i : i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]
    except ValueError:
        raise ConfigError(f"glow.color must look like #rrggbb, got {text!r}") from None


def _number(table: dict, section: str, key: str, default: float, low: float, high: float) -> float:
    value = table.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"{section}.{key} must be a number, got {value!r}")
    if not low <= value <= high:
        raise ConfigError(f"{section}.{key} must be between {low} and {high}, got {value}")
    return float(value)


def parse_config(text: str) -> Config:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"not valid TOML: {error}") from None

    camera = data.get("camera", {})
    detection = data.get("detection", {})
    glow = data.get("glow", {})
    praise = data.get("praise", {})
    defaults = Config()

    device = camera.get("device", defaults.device)
    if isinstance(device, int) and not isinstance(device, bool):
        device = f"/dev/video{device}"
    if not isinstance(device, str):
        raise ConfigError(f"camera.device must be a path or a number, got {device!r}")

    return Config(
        device=device,
        fps=_number(camera, "camera", "fps", defaults.fps, 1, 30),
        limits=Limits(
            neck_drop=_number(detection, "detection", "neck_drop", defaults.limits.neck_drop, 0, 1),
            lean_in=_number(detection, "detection", "lean_in", defaults.limits.lean_in, 0, 2),
            tilt=_number(detection, "detection", "tilt", defaults.limits.tilt, 0, 90),
        ),
        timing=Timing(
            delay=_number(detection, "detection", "delay", defaults.timing.delay, 0, 600),
            release=_number(detection, "detection", "release", defaults.timing.release, 0, 60),
        ),
        glow=Glow(
            color=parse_color(glow["color"]) if "color" in glow else defaults.glow.color,
            strength=_number(glow, "glow", "strength", defaults.glow.strength, 0, 1),
            width=_number(glow, "glow", "width", defaults.glow.width, 0.005, 0.5),
        ),
        praise_every=_number(praise, "praise", "every", defaults.praise_every, 0, 1440),
    )


def save_baseline(posture: Posture, path: Path | None = None) -> None:
    path = path or baseline_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "# Written by `hyprposture calibrate`.\n"
        f"neck = {posture.neck!r}\nface = {posture.face!r}\ntilt = {posture.tilt!r}\n"
    )


def load_baseline(path: Path | None = None) -> Posture | None:
    path = path or baseline_path()
    try:
        data = tomllib.loads(path.read_text())
        posture = Posture(float(data["neck"]), float(data["face"]), float(data["tilt"]))
    except (OSError, KeyError, ValueError, TypeError, tomllib.TOMLDecodeError):
        return None
    return posture if posture.neck > 0 and posture.face > 0 else None
