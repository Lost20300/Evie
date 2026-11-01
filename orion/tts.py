"""Text to speech with Kokoro. Each finished sentence is spoken as soon as it's ready."""

import queue
import re
import sys
import threading
import time
import urllib.request
from typing import Any, Protocol

import numpy as np
import sounddevice as sd
from kokoro_onnx import Kokoro

from .config import PROJECT_ROOT, TTSConfig
from .language import guess_language
from .ui import audio_level

MODEL_DIR = PROJECT_ROOT / "models" / "kokoro"
MODEL_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MODEL_FILE = "kokoro-v1.0.onnx"
VOICES_FILE = "voices-v1.0.bin"
KOKORO_LANGUAGES = {"en": "en-us", "fr": "fr-fr"}
REST_ON_SCREEN = {"en": "The rest is on your screen.", "fr": "Le reste est sur ton écran."}

# Punctuation followed by a space, so "3.5" and "notes.docx" don't end a sentence.
SENTENCE_END = re.compile(r"[.!?…]+[\"'»)\]]*\s+|\n+")
ABBREVIATIONS = {"e.g.", "i.e.", "etc.", "vs.", "mr.", "mrs.", "ms.", "dr.", "m.", "mme."}
CLAUSE_END = re.compile(r"[,;:]\s+")
MAX_WAITING_CHARS = 80
CODE_BLOCK = re.compile(r"```.*?```", re.DOTALL)

EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]")
LINK = re.compile(r"https?://\S+")
MARKDOWN = re.compile(r"\*+|`+|^\s*#+\s*|^\s*>\s*|^\s*[-•]\s+", re.MULTILINE)
# A full path, or a folder name ending in a slash. "and/or" and "TCP/IP" stay as they are.
PATH = re.compile(
    r"(?<![\w.])(?:[A-Za-z]:[\\/]|~[\\/]|\.{0,2}[\\/])[^\s,;]*"
    r"|(?<![\w/.])\.?[\w-]+[\\/](?=[\s,;.]|$)"
)
HIDDEN_NAME_DOT = re.compile(r"(?<![\w.])\.(?=\w)")
NAME_UNDERSCORE = re.compile(r"(?<=\w)_+(?=\w)")


class SentenceSplitter:
    """Collects streamed text and hands back each sentence once it's complete."""

    def __init__(self):
        self.buffer = ""

    def feed(self, text: str) -> list[str]:
        self.buffer = CODE_BLOCK.sub(" ", self.buffer + text)
        # Code isn't speech: hold back an unfinished block until it closes, then drop it.
        fence = self.buffer.find("```")
        ready, held = (self.buffer, "") if fence < 0 else (self.buffer[:fence], self.buffer[fence:])

        sentences = []
        start = 0
        for match in SENTENCE_END.finditer(ready):
            sentence = ready[start:match.end()].strip()
            if not sentence or sentence.lower().split()[-1] in ABBREVIATIONS:
                continue
            sentences.append(sentence)
            start = match.end()

        rest = ready[start:]
        # A long sentence would mean a long silence, so speak up to its last pause.
        pauses = list(CLAUSE_END.finditer(rest)) if len(rest) > MAX_WAITING_CHARS else []
        if pauses:
            cut = pauses[-1].end()
            sentences.append(rest[:cut].strip())
            rest = rest[cut:]
        self.buffer = rest + held
        return sentences

    def flush(self) -> str:
        text = self.buffer.split("```")[0].strip()
        self.buffer = ""
        return text


def last_path_part(match: re.Match) -> str:
    return re.split(r"[\\/]", match.group().rstrip("\\/."))[-1]


def clean_for_speech(text: str) -> str:
    """Removes what the screen can show but a voice shouldn't read out."""
    text = EMOJI.sub("", text)
    text = LINK.sub("", text)
    text = MARKDOWN.sub("", text)
    # Nobody says "C colon backslash Users": keep the name, drop the rest.
    text = PATH.sub(last_path_part, text)
    text = HIDDEN_NAME_DOT.sub("", text)
    return NAME_UNDERSCORE.sub(" ", text).strip()


class Engine(Protocol):
    def synthesize(self, text: str, language: str) -> tuple[np.ndarray, int]: ...


class KokoroEngine:
    def __init__(self, config: TTSConfig):
        self.config = config
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        for name in (MODEL_FILE, VOICES_FILE):
            if not (MODEL_DIR / name).exists():
                print(f"Downloading {name}...", flush=True)
                urllib.request.urlretrieve(MODEL_URL + name, MODEL_DIR / name)
        self.kokoro = Kokoro(str(MODEL_DIR / MODEL_FILE), str(MODEL_DIR / VOICES_FILE))

    def voice(self, language: str) -> str | np.ndarray:
        """One stock voice, or a blend written like "bf_emma:0.7+af_nicole:0.3"."""
        spec = self.config.voices[language]
        if "+" not in spec:
            return spec
        parts = [part.split(":") for part in spec.split("+")]
        return sum(float(weight) * self.kokoro.get_voice_style(name) for name, weight in parts)

    def synthesize(self, text: str, language: str) -> tuple[np.ndarray, int]:
        audio, rate = self.kokoro.create(
            text,
            voice=self.voice(language),
            speed=self.config.speed,
            lang=self.config.accents.get(language, KOKORO_LANGUAGES[language]),
        )
        return np.asarray(audio), rate


class Player:
    def __init__(self, device: int | str | None = None, ui: Any = None):
        self.device = device
        self.ui = ui

    def play(self, audio: np.ndarray, rate: int) -> None:
        sd.play(audio, rate, device=self.device)
        if self.ui:
            self.ui.state("speaking")
            # The orb follows the loudness of what is actually being played.
            step = rate // 20
            for start in range(0, len(audio), step):
                if not sd.get_stream().active:
                    break
                self.ui.level(audio_level(audio[start:start + step]))
                time.sleep(step / rate)
        sd.wait()

    def stop(self) -> None:
        sd.stop()


class Speaker:
    """Runs speech on two background threads, so the LLM never waits for the voice.

    One thread turns sentences into audio while the other plays it. The next
    sentence is therefore often ready before the current one finishes.
    """

    def __init__(self, engine: Engine, player: Any, max_spoken_chars: int = 500):
        self.engine = engine
        self.player = player
        self.max_spoken_chars = max_spoken_chars
        self.spoken_chars = 0
        self.splitter = SentenceSplitter()
        self.language = "en"
        self.stopped = False
        # Sentences queued before an interrupt carry an old generation and get dropped.
        self.generation = 0
        self.to_synthesize: queue.Queue = queue.Queue()
        self.to_play: queue.Queue = queue.Queue()
        threading.Thread(target=self._synthesize_loop, daemon=True).start()
        threading.Thread(target=self._play_loop, daemon=True).start()

    def begin(self, language: str) -> None:
        self.language = language
        self.splitter = SentenceSplitter()
        self.stopped = False
        self.spoken_chars = 0

    def feed(self, text: str) -> None:
        if not self.stopped:
            for sentence in self.splitter.feed(text):
                self._queue(sentence)

    def finish(self) -> None:
        """Speaks whatever is left and waits until the voice has finished."""
        if not self.stopped:
            self._queue(self.splitter.flush())
        # Polling instead of Queue.join(), which would block Ctrl+C on Windows.
        while self.to_synthesize.unfinished_tasks or self.to_play.unfinished_tasks:
            time.sleep(0.05)

    def stop(self) -> None:
        self.stopped = True
        self.generation += 1
        self.player.stop()

    def _queue(self, sentence: str) -> None:
        text = clean_for_speech(sentence)
        if not re.search(r"\w", text) or self.spoken_chars >= self.max_spoken_chars:
            return
        language = guess_language(text, self.language)
        self.to_synthesize.put((self.generation, text, language))
        self.spoken_chars += len(text)
        # Prompts couldn't keep her replies short, so the voice stops here.
        # The whole reply stays on screen.
        if self.spoken_chars >= self.max_spoken_chars:
            self.to_synthesize.put((self.generation, REST_ON_SCREEN[language], language))

    def _synthesize_loop(self) -> None:
        while True:
            generation, text, language = self.to_synthesize.get()
            try:
                if generation == self.generation:
                    audio, rate = self.engine.synthesize(text, language)
                    self.to_play.put((generation, audio, rate))
            except Exception as e:
                # A failed sentence must not end the chat: the text is still on screen.
                print(f"\nVoice error: {e}", flush=True)
            finally:
                self.to_synthesize.task_done()

    def _play_loop(self) -> None:
        while True:
            generation, audio, rate = self.to_play.get()
            try:
                if generation == self.generation:
                    self.player.play(audio, rate)
            except Exception as e:
                print(f"\nVoice error: {e}", flush=True)
            finally:
                self.to_play.task_done()
