"""Pauses whatever is playing while she talks with him, and brings it back after.

Windows knows what's playing in every app, so this works on Apple Music and on a
YouTube video alike, and only what she paused comes back. A small PowerShell helper
stays open and answers in milliseconds: starting one each time would make him wait.
"""

import base64
import queue
import subprocess
import sys
import threading
from pathlib import Path

HELPER_FILE = Path(__file__).with_name("media.ps1")
ANSWER_SECONDS = 2.0


class MusicHold:
    def __init__(self, enabled: bool, resume_after: float):
        self.enabled = enabled
        self.resume_after = resume_after
        self.holding = False
        self.resume_at: float | None = None
        self.helper: subprocess.Popen | None = None
        self.answers: queue.Queue = queue.Queue()

    def _start_helper(self) -> None:
        script = HELPER_FILE.read_text(encoding="utf-8")
        encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
        # Its input closes when she does, even after a crash, so it can't outlive her.
        self.helper = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        threading.Thread(target=self._read_answers, args=(self.helper, self.answers), daemon=True).start()
        if self.answers.get(timeout=ANSWER_SECONDS * 3) != "ready":
            raise OSError("the media helper didn't start")

    @staticmethod
    def _read_answers(helper: subprocess.Popen, answers: queue.Queue) -> None:
        for line in helper.stdout:
            answers.put(line.strip())

    def _ask(self, word: str) -> int:
        """How many apps she's holding. If it fails she just talks over the music."""
        try:
            if self.helper is None or self.helper.poll() is not None:
                self.answers = queue.Queue()
                self._start_helper()
            self.helper.stdin.write(word + "\n")
            self.helper.stdin.flush()
            return int(self.answers.get(timeout=ANSWER_SECONDS))
        except (OSError, ValueError, queue.Empty) as e:
            print(f"Media helper: {type(e).__name__}", file=sys.stderr, flush=True)
            self.helper = None
            return 0

    def hold(self) -> None:
        """Safe to repeat: a song she has just started gets paused too."""
        if not self.enabled:
            return
        self.resume_at = None
        self.holding = self._ask("pause") > 0

    def finished(self, now: float, wait: float | None = None) -> None:
        if self.holding:
            self.resume_at = now + (self.resume_after if wait is None else wait)

    def tick(self, now: float, busy: bool = False) -> None:
        if self.holding and self.resume_at is not None and now >= self.resume_at and not busy:
            self.let_go()

    def let_go(self) -> None:
        if self.holding:
            self._ask("resume")
        self.holding = False
        self.resume_at = None

    def forget(self) -> None:
        """He said to pause, so what she paused stays paused."""
        self._ask("forget")
        self.holding = False
        self.resume_at = None
