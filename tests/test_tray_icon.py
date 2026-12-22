import pytest

pytest.importorskip("gi")
pytest.importorskip("cairo")

from hyprposture.status import LABELS
from hyprposture.tray import icon_color, render_icon  # noqa: E402

RED = (0.9, 0.2, 0.1)


def test_icon_is_argb_bytes_in_the_requested_colour():
    size = 24
    data = render_icon(size, (0.9, 0.2, 0.1, 1.0))
    assert len(data) == size * size * 4
    centre_of_head = (int(size * 0.3) * size + size // 2) * 4
    assert tuple(data[centre_of_head : centre_of_head + 4]) == (255, 230, 51, 26)
    assert tuple(data[:4]) == (0, 0, 0, 0)  # corner is transparent


def test_dimmed_states_keep_colour_but_lower_alpha():
    data = render_icon(24, icon_color("paused", RED))
    centre_of_head = (int(24 * 0.3) * 24 + 12) * 4
    assert data[centre_of_head] == round(255 * 0.4)


def test_state_colours_and_labels():
    assert icon_color("slouching", RED) == (*RED, 1.0)
    assert icon_color("good", RED) != icon_color("slouching", RED)
    assert icon_color("uncalibrated", RED) == icon_color("no-camera", RED)
    states = (
        "good",
        "slouching",
        "away",
        "obscured",
        "paused",
        "calibrating",
        "uncalibrated",
        "no-camera",
    )
    assert set(states) == set(LABELS)
