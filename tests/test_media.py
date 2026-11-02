import time

import pytest

from orion import controls as controls_module
from orion.config import load_config
from orion.controls import Controls
from orion.media import HELPER_FILE, MusicHold


class FakeApps:
    """Stands in for the helper: tracks what's playing and what she paused."""

    def __init__(self, playing=True):
        self.playing = playing
        self.held = False
        self.said = []

    def __call__(self, word):
        self.said.append(word)
        if word == "pause":
            self.held = self.held or self.playing
            self.playing = False
        elif word == "resume":
            self.playing = self.playing or self.held
            self.held = False
        elif word == "forget":
            self.held = False
        return int(self.held)


@pytest.fixture
def apps():
    return FakeApps()


@pytest.fixture
def held(apps):
    hold = MusicHold(True, 1.0)
    hold._ask = apps
    return hold


def test_music_stops_when_she_is_called(held, apps):
    held.hold()
    assert held.holding and not apps.playing


def test_it_comes_back_after_she_finishes(held, apps):
    held.hold()
    held.finished(100.0)
    held.tick(101.5)
    assert apps.playing and not held.holding


def test_it_waits_for_the_pause_after_her_reply(held, apps):
    held.hold()
    held.finished(100.0)
    held.tick(100.5)
    assert not apps.playing and held.holding


def test_it_stays_off_while_she_is_still_answering(held, apps):
    held.hold()
    held.tick(10_000.0)
    assert not apps.playing


def test_it_waits_if_he_is_speaking_again(held, apps):
    held.hold()
    held.finished(100.0)
    held.tick(105.0, busy=True)
    assert not apps.playing
    held.tick(105.0)
    assert apps.playing


def test_after_just_her_name_it_waits_for_the_rest(held, apps):
    held.hold()
    held.finished(100.0, wait=10.0)
    held.tick(105.0)
    assert not apps.playing
    held.tick(110.5)
    assert apps.playing


def test_speaking_again_cancels_the_return(held, apps):
    held.hold()
    held.finished(100.0)
    held.hold()
    held.tick(105.0)
    assert not apps.playing and held.holding


def test_nothing_playing_means_nothing_comes_back():
    apps = FakeApps(playing=False)
    hold = MusicHold(True, 1.0)
    hold._ask = apps
    hold.hold()
    hold.finished(100.0)
    hold.tick(105.0)
    assert not hold.holding and "resume" not in apps.said


def test_a_song_she_just_started_is_held_too(held, apps):
    held.hold()
    apps.playing = True  # Apple Music has just started what he asked for
    held.hold()
    assert not apps.playing and held.holding


def test_turned_off_it_does_nothing(apps):
    hold = MusicHold(False, 1.0)
    hold._ask = apps
    hold.hold()
    assert apps.said == [] and not hold.holding


def test_forgetting_keeps_it_paused(held, apps):
    held.hold()
    held.forget()
    held.finished(100.0)
    held.tick(105.0)
    assert not apps.playing and not held.holding


def test_a_game_gets_the_music_back_at_once(held, apps):
    held.hold()
    held.let_go()
    assert apps.playing


@pytest.fixture
def controls(held, monkeypatch):
    pressed = []
    monkeypatch.setattr(controls_module, "press_media_key", pressed.append)
    control = Controls(lambda action: True)
    control.held = held
    control.pressed = pressed
    return control


@pytest.mark.parametrize("said", ["Evie, pause.", "Evie, mets en pause.", "Evie, arrête la musique.", "pause the music"])
def test_pause_doesnt_start_the_music_she_already_paused(controls, held, apps, said):
    """The key is a toggle, so pressing it here would do the opposite of what he said."""
    held.hold()
    assert controls.handle(said, "en")
    assert controls.pressed == []
    held.finished(100.0)
    held.tick(105.0)
    assert not apps.playing


@pytest.mark.parametrize("said", ["Evie, resume.", "Evie, play.", "Evie, reprends.", "Evie, remets la musique."])
def test_resume_while_she_holds_it_lets_it_come_back(controls, held, apps, said):
    held.hold()
    assert controls.handle(said, "en")
    assert controls.pressed == []
    held.finished(100.0)
    held.tick(105.0)
    assert apps.playing


def test_with_nothing_held_the_key_works_as_before(controls):
    assert controls.handle("Evie, resume.", "en")
    assert controls.pressed == ["media_play_pause"]


def test_pause_never_starts_music_that_was_already_stopped():
    """The key is a toggle, so pressing it with nothing playing would start something."""
    apps = FakeApps(playing=False)
    hold = MusicHold(True, 1.0)
    hold._ask = apps
    pressed = []
    control = Controls(lambda action: True)
    control.held = hold
    original = controls_module.press_media_key
    controls_module.press_media_key = pressed.append
    try:
        hold.hold()
        assert control.handle("Evie, pause.", "en")
    finally:
        controls_module.press_media_key = original
    assert pressed == []


def test_with_the_pausing_turned_off_the_key_works_as_before(monkeypatch, apps):
    pressed = []
    monkeypatch.setattr(controls_module, "press_media_key", pressed.append)
    hold = MusicHold(False, 1.0)
    hold._ask = apps
    control = Controls(lambda action: True)
    control.held = hold
    assert control.handle("Evie, pause.", "en")
    assert pressed == ["media_play_pause"]


def test_next_song_still_works_while_it_is_held(controls, held, apps):
    held.hold()
    assert controls.handle("Evie, next song.", "en")
    assert controls.pressed == ["media_next"]
    held.finished(100.0)
    held.tick(105.0)
    assert apps.playing


def test_controls_work_with_no_voice_mode(monkeypatch):
    pressed = []
    monkeypatch.setattr(controls_module, "press_media_key", pressed.append)
    assert Controls(lambda action: True).handle("Evie, pause.", "en")
    assert pressed == ["media_play_pause"]


def test_a_broken_helper_never_stops_her_answering(monkeypatch):
    def broken(self):
        raise OSError("no PowerShell")

    monkeypatch.setattr(MusicHold, "_start_helper", broken)
    hold = MusicHold(True, 1.0)
    hold.hold()
    assert not hold.holding


def test_the_real_helper_starts_answers_and_ends_with_her():
    hold = MusicHold(True, 1.0)
    assert hold._ask("forget") == 0
    helper = hold.helper
    helper.stdin.close()
    deadline = time.monotonic() + 5
    while helper.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert helper.poll() is not None


def test_only_what_she_paused_can_come_back():
    assert "$held -contains" in HELPER_FILE.read_text(encoding="utf-8")


def test_it_is_on_in_her_settings():
    music = load_config().music
    assert music.pause_while_talking and music.resume_after_seconds == 1
