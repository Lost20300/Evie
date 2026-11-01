import numpy as np
import sounddevice as sd
from pynput import keyboard

from orion.voice import PushToTalk, parse_key


class FakeRecorder:
    def __init__(self, fail=False):
        self.starts = 0
        self.fail = fail

    def start(self):
        if self.fail:
            raise sd.PortAudioError("no microphone")
        self.starts += 1

    def stop(self):
        return np.ones(4, dtype=np.float32)


def test_parses_special_keys_and_letters():
    assert parse_key("F9") == keyboard.Key.f9
    assert parse_key("r") == keyboard.KeyCode.from_char("r")


def test_holding_the_key_gives_one_recording():
    recorder = FakeRecorder()
    talk = PushToTalk("f9", recorder)
    for _ in range(5):
        talk.on_press(keyboard.Key.f9)  # Windows auto-repeat
    talk.on_release(keyboard.Key.f9)
    assert recorder.starts == 1
    assert len(talk.next_result(timeout=0)) == 4
    assert talk.next_result(timeout=0) is None


def test_other_keys_are_ignored():
    recorder = FakeRecorder()
    talk = PushToTalk("f9", recorder)
    talk.on_press(keyboard.Key.f8)
    talk.on_release(keyboard.Key.f8)
    assert recorder.starts == 0 and talk.next_result(timeout=0) is None


def test_no_recording_while_orion_is_busy():
    recorder = FakeRecorder()
    talk = PushToTalk("f9", recorder)
    talk.paused = True
    talk.on_press(keyboard.Key.f9)
    talk.on_release(keyboard.Key.f9)
    assert recorder.starts == 0 and talk.next_result(timeout=0) is None


def test_pressing_the_key_while_she_answers_stops_her():
    stops = []
    recorder = FakeRecorder()
    talk = PushToTalk("f9", recorder, lambda: stops.append(True))
    talk.paused = True
    talk.on_press(keyboard.Key.f9)
    assert stops == [True] and recorder.starts == 0


def test_microphone_errors_are_reported():
    talk = PushToTalk("f9", FakeRecorder(fail=True))
    talk.on_press(keyboard.Key.f9)
    assert isinstance(talk.next_result(timeout=0), sd.PortAudioError)
    assert talk.recording is False
