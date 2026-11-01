"""Measures transcription on tests/audio, then with the LLM loaded, to check VRAM.

Usage: python scripts/measure_stt.py
"""

import re
import subprocess
import sys
import time
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import ollama

from orion.config import load_config
from orion.mic import SAMPLE_RATE
from orion.stt import Transcriber

AUDIO = Path(__file__).resolve().parent.parent / "tests" / "audio"


def load_wav(path: Path) -> np.ndarray:
    """Reads 16-bit PCM into the same format the microphone gives Whisper."""
    with wave.open(str(path)) as wav:
        rate, channels = wav.getframerate(), wav.getnchannels()
        samples = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16)
    audio = samples.reshape(-1, channels).mean(axis=1).astype(np.float32) / 32768
    if rate != SAMPLE_RATE:
        positions = np.arange(0, len(audio), rate / SAMPLE_RATE)
        audio = np.interp(positions, np.arange(len(audio)), audio).astype(np.float32)
    return audio


def words(text: str) -> list[str]:
    return re.findall(r"[\w'’-]+", text.lower())


def gpu_used() -> str:
    return subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader"],
        capture_output=True, text=True,
    ).stdout.strip()


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    config = load_config()
    print(f"GPU before Whisper: {gpu_used()}")
    started = time.perf_counter()
    transcriber = Transcriber(config.stt, config.assistant.name)
    print(f"Whisper loaded in {time.perf_counter() - started:.1f}s, GPU: {gpu_used()}")

    # The first run warms up the GPU, so it says little about normal speed.
    transcriber.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32))

    matched = total = 0
    for wav in sorted(AUDIO.glob("*.wav")):
        expected = wav.with_suffix(".txt").read_text(encoding="utf-8-sig").strip()
        audio = load_wav(wav)
        result = transcriber.transcribe(audio)
        heard, truth = words(result.text), words(expected)
        hits = sum(1 for word in truth if word in heard)
        matched += hits
        total += len(truth)
        ok_language = result.language == wav.stem[:2]
        print(f"{wav.stem:11} lang {result.language} {'OK ' if ok_language else 'BAD'} "
              f"words {hits}/{len(truth)}  {len(audio) / SAMPLE_RATE:4.1f}s audio "
              f"in {result.seconds:4.2f}s: {result.text}")
    print(f"Words matched: {matched}/{total}")

    silence = transcriber.transcribe(np.zeros(SAMPLE_RATE * 3, dtype=np.float32))
    print(f"Silence gives: {silence.text!r}")

    ollama.Client(host=config.llm.host).chat(
        model=config.llm.model,
        messages=[{"role": "user", "content": "Hi"}],
        options={"num_ctx": config.llm.context_tokens},
        keep_alive="5m",
    )
    print(f"GPU with Whisper and the LLM loaded: {gpu_used()}")
    result = transcriber.transcribe(load_wav(AUDIO / "fr_pdf.wav"))
    print(f"Speed with both loaded: {result.seconds:.2f}s")


if __name__ == "__main__":
    main()
