"""Checks timers, controls and dictation on generated speech, through the real Whisper.

Patterns only see what Whisper writes, so this shows the digits, accents and
spellings they really get. Nothing happens on the PC: every action is a stand-in.
Usage: python scripts/measure_actions.py
"""

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np

import orion.controls as controls
import orion.dictation as dictation
from orion.config import load_config
from orion.controls import Controls
from orion.dictation import Dictation
from orion.language import guess_language
from orion.mic import SAMPLE_RATE
from orion.stop_word import is_stop_word
from orion.stt import Transcriber
from orion.timers import Timers
from orion.tts import KokoroEngine
from orion.window import AppWindow

VOICES = {"en": [("af_heart", 1.0), ("am_michael", 1.0)], "fr": [("ff_siwis", 1.0), ("ff_siwis", 1.15)]}
ACCENTS = {"en": "en-us", "fr": "fr-fr"}

COMMANDS = [
    ("fr", "Evie, mets un minuteur de cinq minutes.", "timer"),
    ("fr", "Evie, minuteur de dix minutes.", "timer"),
    ("fr", "Evie, il reste combien de temps ?", "timer"),
    ("fr", "Evie, annule le minuteur.", "timer"),
    ("fr", "Evie, rappelle-moi dans vingt minutes d'appeler maman.", "timer"),
    ("fr", "Evie, rappelle-moi à quinze heures de sortir le linge.", "timer"),
    ("fr", "Evie, mets le son à trente.", "volume 30"),
    ("fr", "Evie, monte le son.", "volume 60"),
    ("fr", "Evie, baisse le son.", "volume 40"),
    ("fr", "Evie, coupe le son.", "mute"),
    ("fr", "Evie, remets le son.", "unmute"),
    ("fr", "Evie, mets en pause.", "media_play_pause"),
    ("fr", "Evie, chanson suivante.", "media_next"),
    ("fr", "Evie, chanson précédente.", "media_previous"),
    ("fr", "Evie, verrouille l'ordi.", "lock"),
    ("fr", "Evie, ferme Discord.", "close discord"),
    ("fr", "Evie, prends en dictée.", "dictation"),
    ("fr", "Evie, transcris.", "dictation"),
    ("en", "Evie, set a timer for five minutes.", "timer"),
    ("en", "Evie, how long is left?", "timer"),
    ("en", "Evie, cancel the timer.", "timer"),
    ("en", "Evie, remind me in twenty minutes to call Mum.", "timer"),
    ("en", "Evie, remind me at three pm to call Mum.", "timer"),
    ("en", "Evie, set the volume to thirty.", "volume 30"),
    ("en", "Evie, turn it up.", "volume 60"),
    ("en", "Evie, turn it down.", "volume 40"),
    ("en", "Evie, mute.", "mute"),
    ("en", "Evie, unmute.", "unmute"),
    ("en", "Evie, pause.", "media_play_pause"),
    ("en", "Evie, next song.", "media_next"),
    ("en", "Evie, previous song.", "media_previous"),
    ("en", "Evie, lock the computer.", "lock"),
    ("en", "Evie, close Discord.", "close discord"),
    ("en", "Evie, start dictation.", "dictation"),
    ("en", "Evie, transcribe.", "dictation"),
]
NOT_COMMANDS = [
    ("fr", "Evie, c'est quoi un minuteur ?"),
    ("fr", "Evie, quelle heure est-il ?"),
    ("fr", "Evie, lance Spotify."),
    ("en", "Evie, explain what a timer is."),
    ("en", "Evie, what is the capital of Peru?"),
    ("en", "Evie, open Discord."),
]
STOP_WORDS = [
    ("en", "Stop."), ("en", "Evie, stop."), ("en", "Enough."), ("en", "Be quiet."),
    ("fr", "Arrête."), ("fr", "Evie, arrête."), ("fr", "Tais-toi."), ("fr", "Ça suffit."),
]
STOPS = [
    ("fr", "Stop dictée."), ("fr", "Arrête la dictée."), ("fr", "Fin de la dictée."),
    ("en", "Stop dictation."), ("en", "Evie, stop dictation."), ("en", "Stop transcribing."),
]


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    config = load_config()
    done: list[str] = []
    level = {"value": 50}

    def set_volume(percent: int) -> None:
        level["value"] = percent
        done.append(f"volume {percent}")

    controls.get_volume = lambda: level["value"]
    controls.set_volume = set_volume
    def set_mute(muted: bool) -> None:
        # Changing the volume also ends a mute, which isn't an action of its own.
        if muted or not done:
            done.append("mute" if muted else "unmute")

    controls.set_mute = set_mute
    controls.press_media_key = done.append
    controls.lock_computer = lambda: done.append("lock")
    controls.find_windows = lambda name: [AppWindow(1, name, name.lower())]
    controls.close_window = lambda window: done.append(f"close {window.program}")
    controls.is_open = lambda window: False
    controls.CLOSE_WAIT_SECONDS = 0
    dictation.to_clipboard = lambda text: None
    dictation.paste = lambda: None

    engine = KokoroEngine(config.tts)
    transcriber = Transcriber(config.stt, config.assistant.name)
    handlers = Controls(lambda action: True, config.system.app_aliases)

    def hear(text: str, language: str, voice: str, speed: float) -> str:
        audio, rate = engine.kokoro.create(text, voice=voice, speed=speed, lang=ACCENTS[language])
        times = np.arange(0, len(audio) / rate, 1 / SAMPLE_RATE)
        heard = np.interp(times, np.arange(len(audio)) / rate, audio).astype(np.float32)
        silence = np.zeros(SAMPLE_RATE // 2, dtype=np.float32)
        return transcriber.transcribe(np.concatenate([silence, heard, silence])).text

    def run(text: str, timers: Timers) -> tuple[str, str | None]:
        done.clear()
        language = guess_language(text, "en")
        reply = timers.handle(text, language)
        if reply:
            return "timer", reply
        talk = Dictation()
        reply = handlers.handle(text, language) or talk.handle(text, language)
        return ("dictation" if talk.active else done[0] if done else "nothing"), reply

    with tempfile.TemporaryDirectory() as folder:
        timers = Timers(Path(folder) / "timers.json")

        print("=== commands ===", flush=True)
        wins = total = 0
        for language, said, expected in COMMANDS:
            for voice, speed in VOICES[language]:
                level["value"] = 50
                if not timers.running:
                    timers.add(600, None, language, time.time())
                heard = hear(said, language, voice, speed)
                kind, reply = run(heard, timers)
                total += 1
                wins += kind == expected
                if kind != expected:
                    print(f"MISS {voice} {speed}: said {said!r} heard {heard!r} -> {kind}", flush=True)
        print(f"Commands {wins}/{total}", flush=True)

        print("=== not commands ===", flush=True)
        wins = total = 0
        for language, said in NOT_COMMANDS:
            for voice, speed in VOICES[language]:
                heard = hear(said, language, voice, speed)
                kind, reply = run(heard, timers)
                total += 1
                wins += kind == "nothing"
                if kind != "nothing":
                    print(f"WRONG {voice} {speed}: said {said!r} heard {heard!r} -> {kind}", flush=True)
        print(f"Left alone {wins}/{total}", flush=True)

        print("=== ending a dictation ===", flush=True)
        wins = total = 0
        for language, said in STOPS:
            for voice, speed in VOICES[language]:
                talk = Dictation()
                talk.handle("dictée", language)
                talk.hear("Bonjour.")
                heard = hear(said, language, voice, speed)
                ended = bool(talk.hear(heard))
                total += 1
                wins += ended
                if not ended:
                    print(f"MISS {voice} {speed}: said {said!r} heard {heard!r}", flush=True)
        print(f"Ended {wins}/{total}", flush=True)

        print("=== stopping her mid-answer ===", flush=True)
        wins = total = 0
        for language, said in STOP_WORDS:
            for voice, speed in VOICES[language]:
                heard = hear(said, language, voice, speed)
                total += 1
                wins += is_stop_word(heard)
                if not is_stop_word(heard):
                    print(f"MISS {voice} {speed}: said {said!r} heard {heard!r}", flush=True)
        print(f"Stopped {wins}/{total}", flush=True)


if __name__ == "__main__":
    main()
