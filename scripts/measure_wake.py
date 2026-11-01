"""Tests hands-free detection on generated speech, using the real VAD and Whisper.

Each phrase is fed in frame by frame, exactly like the live microphone.
Usage: python scripts/measure_wake.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from orion.config import load_config
from orion.mic import FRAME_SAMPLES, SAMPLE_RATE
from orion.stt import Transcriber
from orion.tts import KokoroEngine
from orion.vad import SpeechProbability, UtteranceDetector
from orion.wake import is_addressed

ENGLISH_VOICES = ["af_heart", "am_michael", "bf_emma", "am_puck"]
FRENCH_VOICES = ["ff_siwis"]

FOR_HER = [
    ("en", "Evie, what time is it?"),
    ("en", "Hey Evie, can you open my notes?"),
    ("en", "Evie, read the PDF on my desktop."),
    ("en", "Can you help me with this, Evie?"),
    ("fr", "Evie, lis le PDF sur mon bureau."),
    ("fr", "Salut Evie, ça va ?"),
    ("fr", "Dis Evie, tu peux m'aider ?"),
    ("fr", "Tu peux m'aider, Evie ?"),
]
NOT_FOR_HER = [
    ("en", "Every day I go to class at nine."),
    ("en", "Ivy League schools are really expensive."),
    ("en", "Heavy rain is coming this afternoon."),
    ("en", "The movie was great last night."),
    ("en", "Hey, can you pass me the salt?"),
    ("en", "Eve left early today."),
    ("en", "I think the EV charger is broken."),
    ("fr", "Évidemment, je suis d'accord avec toi."),
    ("fr", "Mon ami Yves arrive demain."),
    ("fr", "Il y a eu une averse ce matin."),
    ("fr", "Et vous, vous venez ce soir ?"),
    ("fr", "Eve est partie tôt aujourd'hui."),
]


def resample(audio: np.ndarray, rate: int) -> np.ndarray:
    positions = np.arange(0, len(audio), rate / SAMPLE_RATE)
    return np.interp(positions, np.arange(len(audio)), audio).astype(np.float32)


def run_phrase(audio, probability, detector):
    """Returns the utterances the detector cut, plus how long it took per second of audio."""
    padding = np.zeros(SAMPLE_RATE, dtype=np.float32)
    noise = np.random.default_rng(0).normal(0, 0.002, len(audio) + 2 * len(padding)).astype(np.float32)
    stream = np.concatenate([padding, audio, padding]) + noise
    probability.reset()
    detector.reset()
    results = []
    started = time.perf_counter()
    for start in range(0, len(stream) - FRAME_SAMPLES, FRAME_SAMPLES):
        frame = stream[start:start + FRAME_SAMPLES]
        utterance = detector.push(frame, probability(frame))
        if utterance is not None:
            results.append(utterance)
    return results, (time.perf_counter() - started) / (len(stream) / SAMPLE_RATE)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    config = load_config()
    engine = KokoroEngine(config.tts)
    transcriber = Transcriber(config.stt, config.assistant.name)
    probability = SpeechProbability()
    detector = UtteranceDetector(config.voice.end_silence_seconds)
    wake_words = config.assistant.wake_words

    for title, phrases, wanted in (("MEANT FOR HER", FOR_HER, True), ("NOT FOR HER", NOT_FOR_HER, False)):
        right = total = 0
        print(f"\n=== {title} ===")
        for language, text in phrases:
            voices = ENGLISH_VOICES if language == "en" else FRENCH_VOICES
            for voice in voices:
                audio, rate = engine.kokoro.create(
                    text, voice=voice, speed=1.0, lang="en-us" if language == "en" else "fr-fr"
                )
                utterances, cost = run_phrase(resample(np.asarray(audio), rate), probability, detector)
                heard = " / ".join(transcriber.transcribe(u).text for u in utterances)
                decided = any(is_addressed(transcriber.transcribe(u).text, wake_words) for u in utterances)
                ok = decided == wanted and len(utterances) == 1
                right += ok
                total += 1
                if not ok:
                    print(f"WRONG {voice}, {len(utterances)} cuts: said {text!r}, heard {heard!r}")
        print(f"Correct: {right}/{total}")
    print(f"\nVAD cost: {cost * 100:.2f}% of one CPU core")


if __name__ == "__main__":
    main()
