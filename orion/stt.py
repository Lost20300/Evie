"""Speech to text with Whisper on the GPU, limited to the languages Jean speaks."""

import os
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from faster_whisper import WhisperModel

from .config import STTConfig

# Whisper's GPU build needs NVIDIA's CUBLAS library. Ollama ships the right
# version, so Evie borrows it instead of installing a second copy.
OLLAMA_CUDA_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/Ollama/lib/ollama/cuda_v12"


@dataclass
class Transcript:
    text: str
    language: str
    seconds: float


class Transcriber:
    def __init__(self, config: STTConfig, hotword: str = ""):
        if config.device == "cuda":
            if not (OLLAMA_CUDA_DIR / "cublas64_12.dll").exists():
                raise RuntimeError(
                    f"cublas64_12.dll is missing from {OLLAMA_CUDA_DIR}. "
                    "Set stt.device to cpu in config.yaml, or reinstall Ollama."
                )
            os.environ["PATH"] = f"{OLLAMA_CUDA_DIR}{os.pathsep}{os.environ['PATH']}"
        self.languages = config.languages
        # Nudges Whisper towards the assistant's name, which it may not expect.
        self.hotword = hotword
        self.model = WhisperModel(
            config.model, device=config.device, compute_type=config.compute_type
        )

    def detect_language(self, audio: np.ndarray) -> str:
        """Whisper scores about 100 languages; only Jean's languages can win."""
        _, _, scores = self.model.detect_language(audio, vad_filter=True)
        scores = dict(scores)
        return max(self.languages, key=lambda code: scores.get(code, 0))

    def transcribe(self, audio: np.ndarray) -> Transcript:
        started = time.perf_counter()
        language = self.detect_language(audio)
        segments, _ = self.model.transcribe(
            audio,
            language=language,
            hotwords=self.hotword or None,
            # Skips silence, the main cause of Whisper inventing words.
            vad_filter=True,
            # Each request stands alone, so one mistake can't carry into the next.
            condition_on_previous_text=False,
        )
        # Segments are generated lazily: the real work happens in this loop.
        text = " ".join(segment.text.strip() for segment in segments).strip()
        return Transcript(text, language, time.perf_counter() - started)
