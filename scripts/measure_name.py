"""Measures whether saying just her name wakes her, and how Whisper spells it.

Voices are generated, so this shows the method works. Jean's voice is the real test.
Usage: python scripts/measure_name.py
"""

import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from orion.config import load_config
from orion.mic import FRAME_SAMPLES, SAMPLE_RATE
from orion.stt import Transcriber
from orion.tts import KokoroEngine
from orion.vad import SpeechProbability, UtteranceDetector
from orion.wake import Attention, read_heard_names

ENGLISH_VOICES = ["af_heart", "af_bella", "af_sarah", "am_michael", "am_puck", "am_adam", "bf_emma", "bm_george"]
FRENCH_VOICES = ["ff_siwis"]
PHRASES = ["Evie", "Evie?", "Evie!", "Hey Evie", "OK Evie"]
FRENCH_PHRASES = ["Evie", "Evie ?", "Evie !", "Hé Evie", "Dis Evie"]
SPEEDS = [0.85, 1.0, 1.15]
NOISE_LEVELS = [0.002, 0.01]


def resample(audio: np.ndarray, rate: int) -> np.ndarray:
    positions = np.arange(0, len(audio), rate / SAMPLE_RATE)
    return np.interp(positions, np.arange(len(audio)), audio).astype(np.float32)


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    config = load_config()
    engine = KokoroEngine(config.tts)
    transcriber = Transcriber(config.stt, config.assistant.name)
    probability = SpeechProbability()
    detector = UtteranceDetector(config.voice.end_silence_seconds)
    attention = Attention(
        config.assistant.wake_words, 10, config.assistant.near_names + read_heard_names()
    )
    random = np.random.default_rng(0)

    spellings: Counter = Counter()
    missed: Counter = Counter()
    woke = cut = total = 0
    for language, voices, phrases in (("en-us", ENGLISH_VOICES, PHRASES), ("fr-fr", FRENCH_VOICES, FRENCH_PHRASES)):
        for voice in voices:
            for phrase in phrases:
                for speed in SPEEDS:
                    audio, rate = engine.kokoro.create(phrase, voice=voice, speed=speed, lang=language)
                    clip = resample(np.asarray(audio), rate)
                    for noise in NOISE_LEVELS:
                        padding = np.zeros(SAMPLE_RATE, dtype=np.float32)
                        stream = np.concatenate([padding, clip, padding])
                        stream = stream + random.normal(0, noise, len(stream)).astype(np.float32)
                        probability.reset()
                        detector.reset()
                        utterances = []
                        for start in range(0, len(stream) - FRAME_SAMPLES, FRAME_SAMPLES):
                            frame = stream[start:start + FRAME_SAMPLES]
                            result = detector.push(frame, probability(frame))
                            if result is not None:
                                utterances.append(result)
                        total += 1
                        if not utterances:
                            cut += 1
                            missed[f"(no speech detected) {voice}"] += 1
                            continue
                        text = transcriber.transcribe(utterances[0]).text
                        spellings[text.strip(" .?!").lower()] += 1
                        ok = attention.hears(text, 0, len(utterances[0]) / SAMPLE_RATE)
                        woke += ok
                        if not ok:
                            missed[text] += 1
    print(f"Woke {woke}/{total}, speech not detected {cut}")
    print("How Whisper wrote it:", spellings.most_common(25))
    print("Missed:", missed.most_common(25))

    # Short words a person might say nearby, and real sentences near her name.
    near_misses = {
        "en-us": ["Every", "Navy", "Heavy", "Ivy", "Evening", "Yes", "No", "Hello", "Thanks", "Lovely", "Maybe", "Okay"],
        "fr-fr": ["Oui", "Non", "Merci", "Envie", "Avis", "Alors", "Voilà", "Bonjour", "Salut", "Ravi", "Évidemment"],
    }
    false_wakes: Counter = Counter()
    checked = 0
    for language, words in near_misses.items():
        voices = ENGLISH_VOICES[:4] if language == "en-us" else FRENCH_VOICES
        for voice in voices:
            for word in words:
                audio, rate = engine.kokoro.create(word, voice=voice, speed=1.0, lang=language)
                padding = np.zeros(int(SAMPLE_RATE * 0.3), dtype=np.float32)
                clip = np.concatenate([padding, resample(np.asarray(audio), rate), padding])
                text = transcriber.transcribe(clip).text
                checked += 1
                if attention.hears(text, 0, len(clip) / SAMPLE_RATE):
                    false_wakes[f"{word} -> {text}"] += 1
    print(f"False wakes on other short words: {sum(false_wakes.values())}/{checked}")
    print("Which:", false_wakes.most_common(15))


if __name__ == "__main__":
    main()
