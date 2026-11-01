import re
import time
from pathlib import Path

import numpy as np
import pytest

from orion import corner as corner_module
from orion.config import UIConfig, load_config
from orion.corner import (
    LINGER_SECONDS, RIBBONS, STATES, Corner, Sphere, blur, box_blur, corner_position, double_size, half_size, hsl,
)
from orion.ui import ORB_FILE, Interface

SIZE = 96


def frames(sphere, state="speaking", level=0.3, count=20):
    for _ in range(count):
        pixels = sphere.frame(1 / 30, state, level)
    return pixels


@pytest.fixture
def ui(monkeypatch):
    interface = Interface(UIConfig(port=0, open_window=False))
    calls = []
    monkeypatch.setattr(interface.corner, "show", lambda: calls.append("show"))
    monkeypatch.setattr(interface.corner, "hide", lambda: calls.append("hide"))
    monkeypatch.setattr("orion.ui.hide_window", lambda: None)
    monkeypatch.setattr("orion.ui.show_window", lambda: None)
    monkeypatch.setattr("orion.ui.find_window", lambda: 123)
    interface.calls = calls
    return interface


@pytest.mark.parametrize("hue, expected", [(0, (1, 0, 0)), (120, (0, 1, 0)), (240, (0, 0, 1))])
def test_colours(hue, expected):
    assert hsl(hue, 0.5) == pytest.approx(np.array(expected))


def test_blurring_spreads_light_without_adding_any():
    image = np.zeros((40, 40, 3), np.float32)
    image[20, 20] = 1
    blurred = blur(image, 3, passes=2)
    assert blurred.sum() == pytest.approx(3, abs=0.01)
    assert blurred[20, 20, 0] < 1 and blurred[20, 24, 0] > 0


def test_a_blur_keeps_every_pixel_in_place():
    image = np.zeros((30, 3), np.float32)
    image[10] = 1
    assert np.argmax(box_blur(image, 2)[:, 0]) in (8, 9, 10, 11, 12)
    assert box_blur(image, 2).shape == image.shape


def test_half_and_double_size():
    image = np.ones((8, 8, 3), np.float32)
    assert half_size(image).shape == (4, 4, 3)
    assert double_size(half_size(image)).shape == (8, 8, 3)


def test_a_frame_is_what_windows_expects():
    pixels = Sphere(SIZE).frame(1 / 30, "listening", 0)
    assert pixels.shape == (SIZE, SIZE, 4) and pixels.dtype == np.uint8


def test_colours_are_never_stronger_than_opacity():
    """Windows breaks up the picture otherwise, because it adds them to what's behind."""
    pixels = frames(Sphere(SIZE))
    assert (pixels[..., :3].max(axis=2) <= pixels[..., 3]).all()


def test_she_fades_out_before_the_edge_of_the_window():
    pixels = frames(Sphere(SIZE))
    assert pixels[0, :, 3].max() == 0 and pixels[-1, :, 3].max() == 0
    assert pixels[:, 0, 3].max() == 0 and pixels[:, -1, 3].max() == 0


def test_she_really_lights_up():
    pixels = frames(Sphere(SIZE))
    assert pixels[..., 3].max() > 200 and (pixels[..., 3] > 0).mean() > 0.3


@pytest.mark.parametrize("state", list(STATES))
def test_every_state_can_be_drawn(state):
    assert frames(Sphere(SIZE), state, 0)[..., 3].max() > 0


def test_states_look_different():
    calm, busy = frames(Sphere(SIZE), "listening", 0, 60), frames(Sphere(SIZE), "thinking", 0, 60)
    assert not np.array_equal(calm, busy)


def test_her_voice_moves_the_sphere():
    assert not np.array_equal(frames(Sphere(SIZE), "speaking", 0), frames(Sphere(SIZE), "speaking", 1))


def test_she_moves_from_frame_to_frame():
    sphere = Sphere(SIZE)
    assert not np.array_equal(frames(sphere), frames(sphere))


def test_her_colour_setting_applies_here_too():
    assert not np.array_equal(frames(Sphere(SIZE)), frames(Sphere(SIZE, hue_shift=120)))


def test_it_matches_the_big_orb():
    source = Path(ORB_FILE).read_text(encoding="utf-8")
    def numbers(text):
        return {key: float(value) for key, value in re.findall(r"(\w+):\s+(-?[\d.]+)", text)}

    for name, values in STATES.items():
        assert numbers(re.search(rf"{name}:\s*\{{(.*?)\}}", source).group(1)) == values
    assert [numbers(line) for line in re.findall(r"\{ tilt:.*?\}", source)] == RIBBONS


@pytest.mark.parametrize("where, expected", [
    ("top-left", (20, 20)),
    ("top-right", (1730, 20)),
    ("bottom-left", (20, 842)),
    ("bottom-right", (1730, 842)),
])
def test_she_sits_in_the_corner_he_chose(where, expected):
    assert corner_position((0, 0, 1920, 1032), 170, where) == expected


def test_she_stays_above_the_taskbar():
    assert corner_position((0, 0, 1920, 1032), 170, "bottom-right")[1] + 170 <= 1032


def test_it_can_be_turned_off(monkeypatch):
    started = []
    monkeypatch.setattr(corner_module.threading, "Thread", lambda **kwargs: started.append(kwargs))
    Corner(UIConfig(corner=False)).show()
    Corner(UIConfig(enabled=False)).show()
    assert started == []


def test_she_stays_through_the_pause_after_a_reply():
    corner = Corner(UIConfig())
    now = time.monotonic()
    corner.called_at = now - 60
    assert corner.should_leave(now, now - LINGER_SECONDS / 2) is False
    assert corner.should_leave(now, None) is False


def test_she_leaves_once_she_has_been_idle_a_while():
    corner = Corner(UIConfig())
    now = time.monotonic()
    corner.called_at = now - 60
    assert corner.should_leave(now, now - LINGER_SECONDS * 2) is True


def test_a_new_call_keeps_her_up_while_her_voice_gets_ready():
    corner = Corner(UIConfig())
    now = time.monotonic()
    corner.called_at = now
    assert corner.should_leave(now, now - 60) is False


def test_hide_means_leave_now():
    corner = Corner(UIConfig())
    corner.hide()
    assert corner.should_leave(time.monotonic(), None) is True


def test_a_failure_in_the_sphere_leaves_her_able_to_try_again(monkeypatch):
    def broken(*args):
        raise OSError("no window")

    monkeypatch.setattr(corner_module, "LayeredWindow", broken)
    monkeypatch.setattr(corner_module.threading, "excepthook", lambda args: None)
    corner = Corner(UIConfig())
    corner.show()
    corner.thread.join(timeout=2)
    assert corner.thread is None


def test_being_called_shows_it_over_other_apps(ui, monkeypatch):
    monkeypatch.setattr("orion.ui.is_in_front", lambda: False)
    ui.called()
    assert ui.calls == ["show"]


def test_being_called_shows_nothing_over_her_big_sphere(ui, monkeypatch):
    monkeypatch.setattr("orion.ui.is_in_front", lambda: True)
    ui.called()
    assert ui.calls == []


def test_it_takes_over_when_she_steps_aside_mid_conversation(ui):
    ui.state("thinking")
    ui.hide()
    assert ui.calls == ["show"]


def test_hiding_her_when_idle_shows_nothing(ui):
    ui.hide()
    assert ui.calls == []


def test_her_big_sphere_coming_back_ends_it(ui, monkeypatch):
    monkeypatch.setattr(ui, "open_window", lambda: None)
    ui.show()
    assert ui.calls == ["hide"]


def test_it_follows_her_state_and_voice(ui):
    ui.state("speaking")
    ui.level(0.7)
    assert ui.corner.state == "speaking" and ui.corner.level == 0.7


def test_speech_that_isnt_for_her_doesnt_show_it(ui):
    """Whisper runs on everything he says, so "thinking" alone must not bring her up."""
    ui.state("thinking")
    ui.state("idle")
    assert ui.calls == []


def test_it_is_on_in_her_settings():
    assert load_config().ui.corner is True
