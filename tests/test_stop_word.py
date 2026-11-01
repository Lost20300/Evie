import time

import numpy as np
import pytest
import sounddevice as sd

from orion.mic import CHECK_SECONDS, FRAME_SAMPLES, MAX_SILENT_SECONDS, SAMPLE_RATE, MicStream
from orion.stop_word import MAX_STOP_SECONDS, StopListener, is_stop_word
from orion.stt import Transcript


@pytest.mark.parametrize("said", [
    "Stop", "stop.", "Evie, stop.", "Stop it!", "stop talking", "Arrête", "Arrête-toi.", "Evie, arrête.",
    "Evie s'arrête.",
    "Tais-toi", "Ça suffit.", "Enough.", "That's enough", "Be quiet.", "Shut up", "Hey Evie, stop.",
])
def test_stop_words(said):
    assert is_stop_word(said)


@pytest.mark.parametrize("said", [
    "Don't stop now", "Stop the music", "Stop signs are red.", "I think that's enough for the report.",
    "Arrête de jouer la musique", "The bus will stop here", "Quiet places are nice", "",
])
def test_a_sentence_that_mentions_stopping_is_not_a_stop(said):
    assert not is_stop_word(said)


class FakeStream:
    def __init__(self, **settings):
        self.started = self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        pass

    def close(self):
        self.closed = True


class FakeTranscriber:
    def __init__(self, text):
        self.text = text
        self.heard = []

    def transcribe(self, audio):
        self.heard.append(len(audio))
        return Transcript(self.text, "en", 0.1)


class ScriptedMic:
    def __init__(self, frames):
        self.frames = list(frames)
        self.listening_for_stop = False

    def next_frame_while_muted(self, timeout):
        return self.frames.pop(0) if self.frames else None


def speech(seconds):
    return [np.ones(FRAME_SAMPLES, dtype=np.float32)] * round(seconds * SAMPLE_RATE / FRAME_SAMPLES)


@pytest.fixture
def scored(monkeypatch):
    """Silero stands aside: any sound is speech, and silence isn't."""

    class Probability:
        def __call__(self, frame):
            return float(frame.max())

    monkeypatch.setattr("orion.stop_word.SpeechProbability", Probability)


def wait_for(condition):
    deadline = time.monotonic() + 2
    while time.monotonic() < deadline and not condition():
        time.sleep(0.01)


def quiet(seconds=1.0):
    return [np.zeros(FRAME_SAMPLES, dtype=np.float32)] * round(seconds * SAMPLE_RATE / FRAME_SAMPLES)


def test_saying_stop_stops_her(scored):
    stopped = []
    mic = ScriptedMic(quiet(0.1) + speech(0.5) + quiet())
    with StopListener(mic, FakeTranscriber("Stop."), lambda: stopped.append(True)):
        assert mic.listening_for_stop
        wait_for(lambda: stopped)
    assert stopped == [True] and not mic.listening_for_stop


def test_other_short_speech_does_not_stop_her(scored):
    stopped = []
    transcriber = FakeTranscriber("Sounds good.")
    mic = ScriptedMic(quiet(0.1) + speech(0.5) + quiet())
    with StopListener(mic, transcriber, lambda: stopped.append(True)):
        wait_for(lambda: transcriber.heard)
    assert stopped == []


def test_long_speech_is_never_even_transcribed(scored):
    transcriber = FakeTranscriber("Stop.")
    mic = ScriptedMic(quiet(0.1) + speech(MAX_STOP_SECONDS + 1) + quiet())
    with StopListener(mic, transcriber, lambda: None):
        wait_for(lambda: not mic.frames)
    assert transcriber.heard == []


@pytest.fixture
def real_looking_mic(monkeypatch):
    streams, counts = [], [2]

    def stream(**settings):
        streams.append(FakeStream(**settings))
        return streams[-1]

    monkeypatch.setattr("orion.mic.sd.InputStream", stream)
    monkeypatch.setattr("orion.mic.sd._terminate", lambda: streams.append("restarted"))
    monkeypatch.setattr("orion.mic.sd._initialize", lambda: None)
    monkeypatch.setattr("orion.mic.count_microphones", lambda: counts[0])
    mic = MicStream("one")
    mic.streams_opened = streams
    mic.counts = counts
    return mic


def later(monkeypatch, seconds):
    now = time.monotonic() + seconds
    monkeypatch.setattr("orion.mic.time.monotonic", lambda: now)


def test_working_mics_are_left_alone(real_looking_mic, monkeypatch):
    real_looking_mic._on_frame(np.zeros(FRAME_SAMPLES))
    later(monkeypatch, CHECK_SECONDS + 0.1)
    real_looking_mic._last_frame = time.monotonic()
    real_looking_mic.keep_alive()
    assert "restarted" not in real_looking_mic.streams_opened


def test_mics_that_went_silent_are_reopened(real_looking_mic, monkeypatch):
    later(monkeypatch, MAX_SILENT_SECONDS + 1)
    real_looking_mic.keep_alive()
    assert "restarted" in real_looking_mic.streams_opened
    assert real_looking_mic.streams_opened[-1].started


def test_a_new_headset_is_noticed(real_looking_mic, monkeypatch):
    later(monkeypatch, CHECK_SECONDS + 0.1)
    real_looking_mic._last_frame = time.monotonic()
    real_looking_mic.counts[0] = 3
    real_looking_mic.keep_alive()
    assert "restarted" in real_looking_mic.streams_opened


def test_it_only_checks_every_few_seconds(real_looking_mic):
    real_looking_mic.counts[0] = 3
    real_looking_mic.keep_alive()
    assert "restarted" not in real_looking_mic.streams_opened


def test_a_failed_reopen_tries_again_instead_of_crashing(real_looking_mic, monkeypatch, capsys):
    def broken(**settings):
        raise sd.PortAudioError("still asleep")

    monkeypatch.setattr("orion.mic.sd.InputStream", broken)
    later(monkeypatch, MAX_SILENT_SECONDS + 1)
    real_looking_mic.keep_alive()
    assert "will try again" in capsys.readouterr().err


def test_frames_only_reach_the_stop_listener_while_it_listens(real_looking_mic):
    mic = real_looking_mic
    mic.muted = True
    mic._on_frame(np.zeros(FRAME_SAMPLES))
    assert mic.next_frame_while_muted(0) is None
    mic.listening_for_stop = True
    mic._on_frame(np.zeros(FRAME_SAMPLES))
    assert mic.next_frame_while_muted(0) is not None and mic.next_frame(0) is None
