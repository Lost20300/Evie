"""Push-to-talk: hold a key to record, release it to get the audio back."""

import queue
from typing import Any, Callable

import numpy as np
import sounddevice as sd
from pynput import keyboard


def parse_key(name: str) -> Any:
    special = getattr(keyboard.Key, name.lower(), None)
    return special if special is not None else keyboard.KeyCode.from_char(name.lower())


class PushToTalk:
    def __init__(self, key_name: str, recorder: Any, on_interrupt: Callable[[], None] | None = None):
        self.key = parse_key(key_name)
        self.recorder = recorder
        self.on_interrupt = on_interrupt
        self.recording = False
        self.paused = False
        # Holds finished recordings, or the error that stopped one.
        self.results: queue.Queue[np.ndarray | Exception] = queue.Queue()

    def on_press(self, key: Any) -> None:
        # Windows repeats key-down while a key is held, so check we aren't already recording.
        if key != self.key or self.recording:
            return
        # The mic stays off while Evie answers, so she never hears herself.
        # Pressing the key then means "stop talking".
        if self.paused:
            if self.on_interrupt:
                self.on_interrupt()
            return
        try:
            self.recorder.start()
            self.recording = True
        except sd.PortAudioError as e:
            self.results.put(e)

    def on_release(self, key: Any) -> None:
        if key == self.key and self.recording:
            self.recording = False
            self.results.put(self.recorder.stop())

    def next_result(self, timeout: float) -> np.ndarray | Exception | None:
        try:
            return self.results.get(timeout=timeout)
        except queue.Empty:
            return None

    def listen(self) -> keyboard.Listener:
        return keyboard.Listener(on_press=self.on_press, on_release=self.on_release)
