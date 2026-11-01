"""Measures how fast Evie starts talking, using the real LLM and voice but no sound.

Each clip is timed as if it were played, then Whisper checks it can be understood.
Usage: python scripts/measure_tts.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

from orion.agent import Agent
from orion.config import build_system_prompt, load_config
from orion.llm import create_llm
from orion.mic import SAMPLE_RATE
from orion.stt import Transcriber
from orion.tools import build_registry
import no_launching  # noqa: F401
from orion.tts import KokoroEngine, Speaker

QUESTIONS = [
    ("en", "Hey, explain what a hash table is in three sentences."),
    ("fr", "Salut, explique-moi ce qu'est une table de hachage en trois phrases."),
    ("en", "What's in my ~/Desktop/Orion folder? Just the gist."),
    ("fr", "Je suis stressé pour mon examen de demain."),
]


class TimingPlayer:
    """Sleeps for each clip's length, like real playback, and keeps the audio."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.started = time.perf_counter()
        self.first_audio = None
        self.free_at = None
        self.silence = 0.0
        self.clips = []

    def play(self, audio, rate):
        now = time.perf_counter()
        if self.first_audio is None:
            self.first_audio = now - self.started
        elif now > self.free_at:
            self.silence += now - self.free_at
        self.clips.append((audio, rate))
        length = len(audio) / rate
        time.sleep(length)
        self.free_at = time.perf_counter()

    def stop(self):
        pass


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    config = load_config()
    engine = KokoroEngine(config.tts)
    engine.synthesize("Warming up.", "en")
    player = TimingPlayer()
    speaker = Speaker(engine, player, config.tts.max_spoken_chars)
    transcriber = Transcriber(config.stt, "")
    agent = Agent(create_llm(config.llm), build_registry(config), build_system_prompt(config))
    agent.ask("Hi")  # loads the LLM, so the timings below show normal speed

    for language, question in QUESTIONS:
        agent.reset()
        player.reset()
        speaker.begin(language)
        answer = agent.ask(question, speaker.feed)
        speaker.finish()
        spoken = sum(len(audio) / rate for audio, rate in player.clips)
        print(f"\n{language}: {question}\nReply: {answer}")
        if player.first_audio is None:
            print("SILENT: nothing was spoken")
            continue
        print(f"First sound after {player.first_audio:.2f}s, {spoken:.1f}s of speech, "
              f"{len(player.clips)} sentences, {player.silence:.2f}s of gaps waiting for audio")
        audio = np.concatenate([clip for clip, _ in player.clips])
        rate = player.clips[0][1]
        positions = np.arange(0, len(audio), rate / SAMPLE_RATE)
        resampled = np.interp(positions, np.arange(len(audio)), audio).astype(np.float32)
        print(f"Whisper heard: {transcriber.transcribe(resampled).text}")


if __name__ == "__main__":
    main()
