"""A whole spoken conversation through her real loop, with generated speech in place of the mic.

Everything between the mic and the speakers is real: speech detection, Whisper, the
model, her replies and her voice. Actions on the PC are stand-ins and no sound plays,
so this can run beside the real Evie. Memory and timers go to a temporary folder.
Usage: python scripts/measure_conversation.py
"""

import dataclasses
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

import orion.__main__ as main
import orion.controls as controls
import orion.dictation as dictation
import orion.mic as mic
import orion.timers as timers
import orion.tts as tts
import orion.ui as ui
from orion.config import load_config
from orion.mic import FRAME_SAMPLES, SAMPLE_RATE
from orion.tools import system
from orion.window import AppWindow

SILENCE_FRAMES = 45
STOP_LINE = "Stop."
STOP_AFTER_SECONDS = 6
ACCENTS = {"en": "en-us", "fr": "fr-fr"}
VOICES = {"en": "af_heart", "fr": "ff_siwis"}
SCRIPT = [
    ("en", "Evie."),
    ("en", "What time is it?"),
    ("en", "Evie, set a timer for five seconds."),
    ("wait", 7),
    ("en", "Evie, turn it up."),
    ("en", "Evie, next song."),
    ("en", "Evie, lock the computer."),
    ("en", "Evie, open Discord."),
    ("en", "Evie, close Discord."),
    ("en", "Yes."),
    ("en", "Evie, open Discord."),
    ("en", "Evie, close Discord."),
    ("en", "No."),
    ("en", "Evie, how much free space is on my C drive?"),
    ("en", "Yes."),
    ("en", "Evie, start dictation."),
    ("en", "Hello everyone, this is my report."),
    ("en", "Evie, delete all my files."),
    ("en", "Stop dictation."),
    ("fr", "Evie, quelle heure est-il ?"),
    ("en", "Evie, how are you doing?"),
    ("en", "Evie, tell me in detail how a car engine works, step by step, with lots of explanation."),
    ("stop", STOP_LINE),
    ("en", "Evie, what's two plus two?"),
]


def frames_of(audio):
    whole = len(audio) // FRAME_SAMPLES * FRAME_SAMPLES
    return [audio[start:start + FRAME_SAMPLES] for start in range(0, whole, FRAME_SAMPLES)]


class ScriptedMic:
    """Stands in for MicStream. Each line starts once she is listening and all is quiet."""

    def __init__(self, device=None):
        self.muted = False
        self.listening_for_stop = False
        self.stop_frames = []
        self.stop_length = 0
        self.stop_at = 0.0
        self.steps = list(STEPS)
        self.frames = []
        self.quiet = 0
        self.resume_at = 0.0

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        pass

    def clear(self):
        pass

    def keep_alive(self):
        pass

    def next_frame_while_muted(self, timeout):
        """The line after a long request is said over her, a few seconds into her answer."""
        time.sleep(FRAME_SAMPLES / SAMPLE_RATE)
        if self.stop_frames and time.monotonic() >= self.stop_at:
            if len(self.stop_frames) == self.stop_length:
                print(f"\n>>> SAID OVER HER: {STOP_LINE}", flush=True)
            return self.stop_frames.pop(0)
        return np.zeros(FRAME_SAMPLES, dtype=np.float32)

    def next_frame(self, timeout):
        if self.muted:
            time.sleep(0.01)
            return None
        if self.frames:
            return self.frames.pop(0)
        if time.monotonic() < self.resume_at:
            time.sleep(FRAME_SAMPLES / SAMPLE_RATE)
            return np.zeros(FRAME_SAMPLES, dtype=np.float32)
        self.quiet += 1
        if self.quiet < SILENCE_FRAMES:
            return np.zeros(FRAME_SAMPLES, dtype=np.float32)
        self.quiet = 0
        if not self.steps:
            raise KeyboardInterrupt
        audio, value = self.steps.pop(0)
        if audio is None:
            self.resume_at = time.monotonic() + value
            return np.zeros(FRAME_SAMPLES, dtype=np.float32)
        print(f"\n>>> SAID: {value}", flush=True)
        self.frames = frames_of(audio)
        if self.steps and self.steps[0][1] == STOP_LINE:
            silence = [np.zeros(FRAME_SAMPLES, dtype=np.float32)] * 15
            self.stop_frames = frames_of(self.steps.pop(0)[0]) + silence
            self.stop_length = len(self.stop_frames)
            self.stop_at = time.monotonic() + STOP_AFTER_SECONDS
        return np.zeros(FRAME_SAMPLES, dtype=np.float32)


def speech(engine, language: str, text: str) -> np.ndarray:
    audio, rate = engine.kokoro.create(text, voice=VOICES[language], speed=1.0, lang=ACCENTS[language])
    times = np.arange(0, len(audio) / rate, 1 / SAMPLE_RATE)
    return np.interp(times, np.arange(len(audio)) / rate, audio).astype(np.float32)


class SilentPlayer:
    """Takes as long as the real voice would, so "stop" arrives while she's talking."""

    def __init__(self, device=None, ui=None):
        self.ui = ui
        self.stopped = False

    def play(self, audio, rate):
        if self.ui:
            self.ui.state("speaking")
        self.stopped = False
        end = time.monotonic() + len(audio) / rate
        while time.monotonic() < end and not self.stopped:
            time.sleep(0.01)
        if self.stopped:
            print("[VOICE CUT OFF]", flush=True)

    def stop(self):
        self.stopped = True


def main_test() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    actions: list[str] = []
    level = {"value": 50}
    windows = {"open": True}

    def note(text):
        actions.append(text)
        print(f"[ACTION] {text}", flush=True)

    def set_volume(percent):
        level["value"] = percent
        note(f"volume set to {percent}")

    def close(window):
        windows["open"] = False
        note(f"closed {window.program}")

    controls.get_volume = lambda: level["value"]
    controls.set_volume = set_volume
    controls.set_mute = lambda muted: None
    controls.press_media_key = lambda key: note(f"pressed {key}")
    controls.lock_computer = lambda: note("locked the computer")
    controls.find_windows = lambda name: [AppWindow(1, name, name.lower())] if windows["open"] else []
    controls.close_window = close
    controls.is_open = lambda window: False
    controls.CLOSE_WAIT_SECONDS = 0
    dictation.to_clipboard = lambda text: note(f"clipboard: {text!r}")
    dictation.paste = lambda: note("pasted at the cursor")
    os.startfile = lambda path: note(f"started {path}")
    system.launch = lambda app_id: (windows.update(open=True), note(f"launched {app_id}"))[1]
    ui.hide_window = lambda: note("she stepped aside")
    ui.show_window = lambda: None
    tts.Player = SilentPlayer
    synthesize = tts.KokoroEngine.synthesize

    def spoken(self, text, language):
        print(f"[SPOKEN, {language}] {text}", flush=True)
        return synthesize(self, text, language)

    tts.KokoroEngine.synthesize = spoken

    real_load = load_config
    folder = tempfile.mkdtemp()
    timers.TIMERS_FILE = Path(folder) / "timers.json"
    timers.Timers.__init__.__defaults__ = (timers.TIMERS_FILE,)

    def load():
        config = real_load()
        config.ui.port = 0
        config.ui.open_window = False
        config.music.pause_while_talking = False
        config.memory.path = str(Path(folder) / "memory.sqlite")
        return config

    main.load_config = load
    global STEPS
    engine = tts.KokoroEngine(real_load().tts)
    STEPS = [
        (None, value) if language == "wait"
        else (speech(engine, "en" if language == "stop" else language, value), value)
        for language, value in SCRIPT
    ]
    mic.MicStream = ScriptedMic

    agent, name = main.build_agent()
    tool = agent.tools._tools["run_command"]
    agent.tools._tools["run_command"] = dataclasses.replace(
        tool, run=lambda args: note(f"ran {args.command}") or "C: has 312 GB free of 953 GB."
    )
    main.run_listen(agent, name)
    print("\n=== everything that happened on the PC ===")
    for action in actions:
        print(action)


STEPS: list = []

if __name__ == "__main__":
    main_test()
