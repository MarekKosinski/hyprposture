import pytest

from hyprposture.config import (
    DEFAULT_CONFIG,
    Config,
    ConfigError,
    load_baseline,
    load_config,
    parse_config,
    save_baseline,
)
from hyprposture.metrics import Posture


def test_default_file_matches_built_in_defaults():
    assert parse_config(DEFAULT_CONFIG) == Config()
    assert parse_config("") == Config()


def test_overrides():
    config = parse_config(
        "[camera]\ndevice = 2\nfps = 10\n[detection]\nneck_drop = 0.2\ntilt = 0\ndelay = 6\n"
        '[glow]\ncolor = "#00ff80"\nstrength = 1\n'
    )
    assert config.device == "/dev/video2"
    assert config.fps == 10
    assert config.limits.neck_drop == 0.2 and config.limits.tilt == 0
    assert config.limits.lean_in == Config().limits.lean_in
    assert config.timing.delay == 6
    assert config.glow.color == pytest.approx((0, 1, 128 / 255))


@pytest.mark.parametrize(
    "text",
    [
        "[detection]\nneck_drop = 5",
        '[detection]\ndelay = "soon"',
        "[camera]\nfps = 0",
        '[glow]\ncolor = "red"',
        "[glow\n",
    ],
)
def test_rejects_bad_values(text):
    with pytest.raises(ConfigError):
        parse_config(text)


def test_load_creates_the_file_on_first_run(tmp_path):
    path = tmp_path / "hyprposture" / "config.toml"
    assert load_config(path) == Config()
    assert path.read_text() == DEFAULT_CONFIG


def test_baseline_round_trip(tmp_path):
    path = tmp_path / "state" / "baseline.toml"
    assert load_baseline(path) is None
    posture = Posture(0.3912345678, 0.4212345, -4.75)
    save_baseline(posture, path)
    assert load_baseline(path) == posture
    path.write_text("neck = 0\nface = 1\ntilt = 0\n")
    assert load_baseline(path) is None
