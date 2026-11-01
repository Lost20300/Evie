"""Finds where speech starts and ends in the live microphone audio."""

from collections import deque

import numpy as np
from faster_whisper.vad import get_vad_model

from .mic import FRAME_SAMPLES, SAMPLE_RATE

FRAME_SECONDS = FRAME_SAMPLES / SAMPLE_RATE
CONTEXT_SAMPLES = 64
START_FRAMES = 3         # about 0.1 s of speech in a row, so a cough or click doesn't count
PRE_ROLL_SECONDS = 0.4   # speech is only confirmed after it starts, so keep what came just before
MIN_SPEECH_SECONDS = 0.2  # short enough for a quick "oui"
MAX_UTTERANCE_SECONDS = 30.0


class SpeechProbability:
    """Silero VAD, one frame at a time. Gives each frame a 0 to 1 speech score."""

    def __init__(self):
        self.session = get_vad_model().session
        self.reset()

    def reset(self) -> None:
        # Silero is a recurrent network: h and c are its memory of the audio so far.
        self.h = np.zeros((1, 1, 128), dtype=np.float32)
        self.c = np.zeros((1, 1, 128), dtype=np.float32)
        self.context = np.zeros(CONTEXT_SAMPLES, dtype=np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        batch = np.concatenate([self.context, frame])[np.newaxis, :]
        output, self.h, self.c = self.session.run(
            None, {"input": batch, "h": self.h, "c": self.c}
        )
        self.context = frame[-CONTEXT_SAMPLES:]
        return float(np.ravel(output)[0])


class UtteranceDetector:
    """Turns a stream of scored frames into whole utterances."""

    def __init__(self, end_silence_seconds: float = 0.8, threshold: float = 0.5):
        self.threshold = threshold
        # Harder to end speech than to start it, so one quiet syllable doesn't cut Jean off.
        self.end_threshold = threshold - 0.15
        self.end_frames = round(end_silence_seconds / FRAME_SECONDS)
        self.reset()

    def reset(self) -> None:
        self.pre_roll: deque[np.ndarray] = deque(maxlen=round(PRE_ROLL_SECONDS / FRAME_SECONDS))
        self.chunks: list[np.ndarray] = []
        self.speaking = False
        self.voiced = 0
        self.silent = 0

    def push(self, frame: np.ndarray, probability: float) -> np.ndarray | None:
        """Returns the finished utterance on the frame that ends it, otherwise None."""
        if not self.speaking:
            self.pre_roll.append(frame)
            self.voiced = self.voiced + 1 if probability >= self.threshold else 0
            if self.voiced >= START_FRAMES:
                self.speaking = True
                self.chunks = list(self.pre_roll)
                self.silent = 0
            return None

        self.chunks.append(frame)
        if probability >= self.end_threshold:
            self.voiced += 1
            self.silent = 0
        else:
            self.silent += 1
        too_long = len(self.chunks) * FRAME_SECONDS >= MAX_UTTERANCE_SECONDS
        if self.silent < self.end_frames and not too_long:
            return None

        audio = np.concatenate(self.chunks)
        long_enough = self.voiced * FRAME_SECONDS >= MIN_SPEECH_SECONDS
        self.reset()
        return audio if long_enough else None
