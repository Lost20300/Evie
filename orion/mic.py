"""Records the microphone into memory. Nothing is ever written to disk."""

import ctypes
import queue
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from functools import partial

import numpy as np
import sounddevice as sd

# Whisper was trained on 16 kHz mono audio, so we record in exactly that format.
SAMPLE_RATE = 16000
# Silero VAD reads 32 ms at a time, which is exactly 512 samples at 16 kHz.
FRAME_SAMPLES = 512
# How many frames one mic can get ahead before we stop waiting for the others.
MAX_FRAMES_AHEAD = 8
# Windows lists these as inputs, but they aren't microphones.
NOT_MICROPHONES = ("sound mapper", "primary sound", "stereo mix")
# How often she checks that the mics still work, and how long no sound at all means they don't.
CHECK_SECONDS = 2.0
MAX_SILENT_SECONDS = 3.0


def count_microphones() -> int:
    """Asks Windows directly: PortAudio only knows what it found when it started."""
    return ctypes.windll.winmm.waveInGetNumDevs()


def find_microphones(device: int | str | None) -> list[int | str | None]:
    """"auto" means every real mic. Windows lists each one per audio system; MME accepts 16 kHz."""
    if device != "auto":
        return [device]
    mme = [number for number, api in enumerate(sd.query_hostapis()) if api["name"] == "MME"]
    return [
        number for number, info in enumerate(sd.query_devices())
        if info["hostapi"] in mme and info["max_input_channels"] > 0
        and not any(word in info["name"].lower() for word in NOT_MICROPHONES)
    ]


class LoudestMic:
    """Hears through several mics at once and keeps the loudest, 32 ms at a time.

    With a headset on, the laptop's mic heard nothing in a real test, and with nothing
    plugged in the jack is silent, so the right mic wins with no setting to change.
    Adding the mics together instead made Whisper hear nonsense in the same test.
    """

    def __init__(self, device: int | str | None, deliver: Callable[[np.ndarray], None]):
        self.deliver = deliver
        self.lock = threading.Lock()
        self.streams = self._open(find_microphones(device))
        self.waiting: list[deque[np.ndarray]] = [deque() for _ in self.streams]

    def _open(self, devices: list[int | str | None]) -> list[sd.InputStream]:
        streams, errors = [], []
        for device in devices:
            try:
                streams.append(sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    blocksize=FRAME_SAMPLES,
                    channels=1,
                    dtype="float32",
                    device=device,
                    callback=partial(self._on_audio, len(streams)),
                ))
            except sd.PortAudioError as e:
                errors.append(e)
        if not streams:
            raise errors[0] if errors else sd.PortAudioError("No microphone found")
        return streams

    def _on_audio(self, source: int, data, frames, time, status) -> None:
        # Runs on each mic's audio thread for every block of sound. flatten() makes
        # a copy, which matters: sounddevice reuses this buffer for the next block.
        with self.lock:
            self.waiting[source].append(data.flatten())
            # A mic that stops delivering must not hold back the others.
            if all(self.waiting) or len(self.waiting[source]) > MAX_FRAMES_AHEAD:
                ready = [waiting.popleft() for waiting in self.waiting if waiting]
                self.deliver(max(ready, key=lambda frame: np.mean(frame ** 2)))

    def start(self) -> None:
        for stream in self.streams:
            stream.start()

    def close(self) -> None:
        for stream in self.streams:
            stream.stop()
            stream.close()


class Recorder:
    def __init__(self, device: int | str | None = None):
        self.device = device
        self._chunks: list[np.ndarray] = []
        self._mic: LoudestMic | None = None

    def start(self) -> None:
        self._chunks = []
        self._mic = LoudestMic(self.device, self._chunks.append)
        self._mic.start()

    def stop(self) -> np.ndarray:
        self._mic.close()
        self._mic = None
        if not self._chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(self._chunks)


class MicStream:
    """Always-on microphone for hands-free mode, delivering fixed-size frames."""

    def __init__(self, device: int | str | None = None):
        self.device = device
        self.muted = False
        # While she talks, frames go to a separate queue that only listens for "stop".
        self.listening_for_stop = False
        self._frames: queue.Queue[np.ndarray] = queue.Queue()
        self._frames_while_muted: queue.Queue[np.ndarray] = queue.Queue()
        self._mic = LoudestMic(device, self._on_frame)
        self._last_frame = time.monotonic()
        self._next_check = self._last_frame + CHECK_SECONDS
        self._known_mics = count_microphones()

    def _on_frame(self, frame: np.ndarray) -> None:
        self._last_frame = time.monotonic()
        if not self.muted:
            self._frames.put(frame)
        elif self.listening_for_stop:
            self._frames_while_muted.put(frame)

    def __enter__(self) -> "MicStream":
        self._mic.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self._mic.close()

    def next_frame(self, timeout: float) -> np.ndarray | None:
        try:
            return self._frames.get(timeout=timeout)
        except queue.Empty:
            return None

    def next_frame_while_muted(self, timeout: float) -> np.ndarray | None:
        try:
            return self._frames_while_muted.get(timeout=timeout)
        except queue.Empty:
            return None

    def clear(self) -> None:
        for frames in (self._frames, self._frames_while_muted):
            while not frames.empty():
                frames.get_nowait()

    def keep_alive(self) -> None:
        """Waking from sleep or plugging in a headset can leave the mics silent or out of date."""
        now = time.monotonic()
        if now < self._next_check:
            return
        self._next_check = now + CHECK_SECONDS
        if now - self._last_frame > MAX_SILENT_SECONDS or count_microphones() != self._known_mics:
            self.reopen()

    def reopen(self) -> None:
        try:
            self._mic.close()
        except sd.PortAudioError:
            pass  # it may already be gone, which is why we're here
        # PortAudio keeps its first list of devices, so it has to start over to see new ones.
        sd._terminate()
        sd._initialize()
        self._known_mics = count_microphones()
        self._last_frame = time.monotonic()
        try:
            self._mic = LoudestMic(self.device, self._on_frame)
            self._mic.start()
            print("Microphones reopened.", file=sys.stderr, flush=True)
        except (sd.PortAudioError, ValueError) as e:
            print(f"Could not reopen the microphones, will try again: {e}", file=sys.stderr, flush=True)
