import pytest

from hyprposture.config import (
    Config,
    ConfigError,
    ConfigFile,
    load_baseline,
    parse_config,
    render_config,
    save_baseline,
)
from hyprposture.metrics import Posture


def test_default_file_matches_built_in_defaults():
    assert parse_config(render_config(Config())) == Config()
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
    assert ConfigFile(path).load() == Config()
    assert path.read_text() == render_config(Config())


def test_notices_outside_edits_but_not_its_own_saves(tmp_path):
    import os

    file = ConfigFile(tmp_path / "config.toml")
    config = file.load()
    assert not file.changed()
    file.save(config)
    assert not file.changed()

    file.path.write_text("[detection]\ndelay = 9\n")
    os.utime(file.path, ns=(1, 1))  # make sure the timestamp differs
    assert file.changed()
    assert file.load().timing.delay == 9
    assert not file.changed()


def test_a_broken_edit_is_reported_once_not_on_every_poll(tmp_path):
    file = ConfigFile(tmp_path / "config.toml")
    file.load()
    file.path.write_text("[detection\n")
    assert file.changed()
    with pytest.raises(ConfigError):
        file.load()
    assert not file.changed()


def test_baseline_round_trip(tmp_path):
    path = tmp_path / "state" / "baseline.toml"
    assert load_baseline(path) is None
    posture = Posture(0.3912345678, 0.4212345, -4.75)
    save_baseline(posture, path)
    assert load_baseline(path) == posture
    path.write_text("neck = 0\nface = 1\ntilt = 0\n")
    assert load_baseline(path) is None


def test_saved_settings_read_back_the_same(tmp_path):
    from dataclasses import replace

    from hyprposture.config import Glow
    from hyprposture.judge import Limits, Timing

    config = replace(
        Config(),
        device="/dev/video4",
        fps=8,
        limits=Limits(neck_drop=0.185, lean_in=0, tilt=12.5),
        timing=Timing(delay=6.5, release=0.5),
        glow=Glow(color=(0, 128 / 255, 1), strength=0.35, width=0.045),
    )
    file = ConfigFile(tmp_path / "config.toml")
    file.save(config)
    assert ConfigFile(file.path).load() == config
    assert "# " in file.path.read_text()  # the explanations are kept
