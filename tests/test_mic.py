import numpy as np
import pytest
import sounddevice as sd

from orion.mic import FRAME_SAMPLES, MAX_FRAMES_AHEAD, LoudestMic, MicStream, Recorder, find_microphones


class FakeStream:
    def __init__(self, device, callback, **settings):
        self.device = device
        self.callback = callback
        self.started = self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        pass

    def close(self):
        self.closed = True

    def hears(self, level):
        self.callback(np.full((FRAME_SAMPLES, 1), level, dtype=np.float32), FRAME_SAMPLES, None, None)


@pytest.fixture
def fake_mics(monkeypatch):
    monkeypatch.setattr("orion.mic.sd.InputStream", FakeStream)


def two_mics(heard):
    mic = LoudestMic("auto", heard.append)
    return mic, *mic.streams


@pytest.fixture
def auto_finds_two(monkeypatch):
    monkeypatch.setattr("orion.mic.find_microphones", lambda device: [1, 2])


def test_auto_keeps_only_real_mics(monkeypatch):
    apis = [{"name": "MME"}, {"name": "Windows WASAPI"}]
    devices = [
        {"name": "Microsoft Sound Mapper - Input", "hostapi": 0, "max_input_channels": 2},
        {"name": "External Microphone (Realtek(R)", "hostapi": 0, "max_input_channels": 2},
        {"name": "Microphone Array (Realtek(R) Au", "hostapi": 0, "max_input_channels": 2},
        {"name": "Headphones (Realtek(R) Audio)", "hostapi": 0, "max_input_channels": 0},
        {"name": "Stereo Mix (Realtek(R) Audio)", "hostapi": 0, "max_input_channels": 2},
        {"name": "External Microphone (Realtek(R) Audio)", "hostapi": 1, "max_input_channels": 2},
    ]
    monkeypatch.setattr("orion.mic.sd.query_hostapis", lambda: apis)
    monkeypatch.setattr("orion.mic.sd.query_devices", lambda: devices)
    assert find_microphones("auto") == [1, 2]


@pytest.mark.parametrize("device", [None, 3, "Microphone Array MME"])
def test_a_named_mic_is_used_as_it_is(device):
    assert find_microphones(device) == [device]


def test_the_headset_wins_while_the_laptop_mic_hears_nothing(fake_mics, auto_finds_two):
    heard = []
    _, headset, laptop = two_mics(heard)
    headset.hears(0.02)
    laptop.hears(0.001)
    assert len(heard) == 1 and heard[0][0] == pytest.approx(0.02)


def test_the_laptop_mic_wins_when_the_jack_is_silent(fake_mics, auto_finds_two):
    heard = []
    _, headset, laptop = two_mics(heard)
    headset.hears(0.0)
    laptop.hears(0.02)
    assert len(heard) == 1 and heard[0][0] == pytest.approx(0.02)


def test_she_waits_for_every_mic_before_choosing(fake_mics, auto_finds_two):
    heard = []
    _, headset, _ = two_mics(heard)
    headset.hears(0.02)
    assert heard == []


def test_a_mic_that_stops_cannot_hold_back_the_other(fake_mics, auto_finds_two):
    heard = []
    _, headset, _ = two_mics(heard)
    for _ in range(MAX_FRAMES_AHEAD + 1):
        headset.hears(0.02)
    assert len(heard) == 1


def test_a_mic_that_will_not_open_is_skipped(monkeypatch, auto_finds_two):
    def picky(device, **settings):
        if device == 1:
            raise sd.PortAudioError("busy")
        return FakeStream(device, **settings)

    monkeypatch.setattr("orion.mic.sd.InputStream", picky)
    heard = []
    mic = LoudestMic("auto", heard.append)
    assert [stream.device for stream in mic.streams] == [2]
    mic.streams[0].hears(0.02)
    assert len(heard) == 1


def test_no_mic_at_all_is_a_clear_error(fake_mics, monkeypatch):
    monkeypatch.setattr("orion.mic.find_microphones", lambda device: [])
    with pytest.raises(sd.PortAudioError, match="No microphone"):
        LoudestMic("auto", print)


def test_a_muted_stream_ignores_the_mic(fake_mics):
    with MicStream("one") as mic:
        mic.muted = True
        mic._mic.streams[0].hears(0.02)
        assert mic.next_frame(timeout=0) is None
        mic.muted = False
        mic._mic.streams[0].hears(0.02)
        assert mic.next_frame(timeout=0) is not None


def test_every_mic_opens_and_closes(fake_mics, auto_finds_two):
    with MicStream("auto") as mic:
        streams = mic._mic.streams
        assert all(stream.started for stream in streams)
    assert all(stream.closed for stream in streams)


def test_push_to_talk_records_the_loudest_mic(fake_mics, auto_finds_two):
    recorder = Recorder("auto")
    recorder.start()
    headset, laptop = recorder._mic.streams
    headset.hears(0.02)
    laptop.hears(0.001)
    assert recorder.stop() == pytest.approx(np.full(FRAME_SAMPLES, 0.02))


def test_a_recording_with_no_sound_is_empty(fake_mics):
    recorder = Recorder("one")
    recorder.start()
    assert len(recorder.stop()) == 0
