"""Lets Jean say "stop" while she talks, since F9 needs a hand on the keyboard.

The mic stays muted for the conversation, so she still can't answer herself. This
only looks for a very short phrase that is nothing but a stop word.
"""

import re
import threading
from typing import Any, Callable

from .mic import SAMPLE_RATE
from .vad import SpeechProbability, UtteranceDetector
from .wake import REQUEST_END, REQUEST_START

STOP_WORD = re.compile(
    REQUEST_START + r"(?:stop(?:\s+(?:it|talking))?|stoppe|(?:s['’])?arr[eê]te(?:[- ]toi)?|tais[- ]toi|[çc]a suffit|"
    r"(?:that['’]s\s+)?enough|shut\s+up|be\s+quiet|quiet|silence)" + REQUEST_END,
    re.IGNORECASE,
)
# Anything longer is someone talking, or her own voice through the speakers.
MAX_STOP_SECONDS = 2.0
# A stop has to work quickly, so it doesn't wait for the usual pause.
END_SILENCE_SECONDS = 0.3
WAIT_SECONDS = 0.1


def is_stop_word(text: str) -> bool:
    return STOP_WORD.match(text) is not None


class StopListener:
    """Used with "with" around anything she says."""

    def __init__(self, mic: Any, transcriber: Any, stop: Callable[[], None]):
        self.mic = mic
        self.transcriber = transcriber
        self.stop = stop
        self.running = False
        self.thread: threading.Thread | None = None

    def __enter__(self) -> "StopListener":
        self.running = True
        self.mic.listening_for_stop = True
        self.thread = threading.Thread(target=self._listen, daemon=True)
        self.thread.start()
        return self

    def __exit__(self, *exc_info) -> None:
        self.running = False
        self.mic.listening_for_stop = False
        self.thread.join()

    def _listen(self) -> None:
        probability = SpeechProbability()
        detector = UtteranceDetector(END_SILENCE_SECONDS)
        while self.running:
            frame = self.mic.next_frame_while_muted(WAIT_SECONDS)
            if frame is None:
                continue
            utterance = detector.push(frame, probability(frame))
            if utterance is None or len(utterance) > MAX_STOP_SECONDS * SAMPLE_RATE:
                continue
            if is_stop_word(self.transcriber.transcribe(utterance).text):
                self.stop()
