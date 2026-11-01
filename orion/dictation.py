"""Dictation: Jean talks, Whisper writes, and the text lands at his cursor. It all stays on this PC.

The dictated text is never saved, and it never reaches the agent, so saying
"Evie, delete my files" in the middle of a dictation only types those words.
"""

import ctypes
import re
import time
from ctypes import wintypes

from .wake import REQUEST_END, REQUEST_START

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
# Another app can hold the clipboard for a moment, so she tries a few times.
CLIPBOARD_TRIES = 10
CLIPBOARD_WAIT_SECONDS = 0.05
# Lets Windows finish updating the clipboard before the paste reads it.
PASTE_DELAY_SECONDS = 0.1

# The spellings Whisper really writes, like "dicter" and "transcrit".
_DICTEE = r"(?:dict[ée]e?s?|dicter)"
_DICTATION = rf"(?:{_DICTEE}|dictation|dictating|transcription|transcribing)"
START = re.compile(
    REQUEST_START + rf"(?:(?:prends?|fais|commence|d[ée]marre|lance)\s+(?:en\s+|une\s+|la\s+)?{_DICTEE}|"
    rf"(?:commence|d[ée]marre|lance)\s+(?:une\s+|la\s+)?transcription|{_DICTEE}|transcri[st]|transcrire|"
    r"(?:start|star|begin|take)\s+(?:a\s+)?(?:dictation|dictating|transcribing|transcription)|"
    r"dictation|transcribe)" + REQUEST_END,
    re.IGNORECASE,
)
_NAME = r"(?:(?:hey\s+|ok\s+|dis\s+)?evie\s*[,:.]?\s*)?"
STOP = re.compile(
    r"^(?P<before>.*?)[\s,.]*" + _NAME +
    rf"(?:stop|stoppe|arr[eê]te|fin|termine|finis?|end)\s+(?:la\s+|de\s+|de\s+la\s+|the\s+)?{_DICTATION}\W*$",
    re.IGNORECASE | re.DOTALL,
)
CANCEL = re.compile(
    r"^\W*" + _NAME + rf"(?:annule|efface|oublie|cancel|discard)\s+(?:la\s+|the\s+)?{_DICTATION}\W*$",
    re.IGNORECASE,
)

STARTED = {
    "en": "Go ahead. Say stop dictation when you're done.",
    "fr": "Vas-y, je t'écoute. Dis arrête la dictée quand tu as fini.",
}
PASTED = {
    "en": "It's at your cursor, and on your clipboard too.",
    "fr": "C'est à ton curseur, et aussi dans ton presse-papiers.",
}
CANCELLED = {"en": "Dictation cancelled, nothing was pasted.", "fr": "Dictée annulée, rien n'a été collé."}
NOTHING_HEARD = {"en": "I didn't hear anything to write.", "fr": "Je n'ai rien entendu à écrire."}


def to_clipboard(text: str) -> None:
    """Windows' own clipboard API. clip.exe was simpler, but it pasted an invisible character."""
    # Their own copies of the DLLs, so these type settings stay out of window.py's way.
    user32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE

    data = text.encode("utf-16-le") + b"\0\0"
    memory = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    ctypes.memmove(kernel32.GlobalLock(memory), data, len(data))
    kernel32.GlobalUnlock(memory)
    for _ in range(CLIPBOARD_TRIES):
        if user32.OpenClipboard(None):
            user32.EmptyClipboard()
            # From here on the memory belongs to Windows, so it is never freed.
            user32.SetClipboardData(CF_UNICODETEXT, memory)
            user32.CloseClipboard()
            return
        time.sleep(CLIPBOARD_WAIT_SECONDS)
    raise OSError("The clipboard is busy.")


def paste() -> None:
    # Imported here so that plain text chat starts fast.
    from pynput import keyboard

    controller = keyboard.Controller()
    time.sleep(PASTE_DELAY_SECONDS)
    with controller.pressed(keyboard.Key.ctrl):
        controller.tap("v")


class Dictation:
    def __init__(self):
        self.parts: list[str] | None = None
        self.language = "en"

    @property
    def active(self) -> bool:
        return self.parts is not None

    def handle(self, text: str, language: str) -> str | None:
        if not START.match(text):
            return None
        self.parts = []
        self.language = language
        return STARTED[language]

    def hear(self, text: str) -> str | None:
        """Takes one spoken phrase. Returns what she says once the dictation is over."""
        if CANCEL.match(text):
            self.parts = None
            return CANCELLED[self.language]
        ending = STOP.match(text)
        spoken = ending["before"] if ending else text
        if spoken.strip():
            self.parts.append(spoken.strip())
        if not ending:
            return None
        written = " ".join(self.parts)
        self.parts = None
        if not written:
            return NOTHING_HEARD[self.language]
        to_clipboard(written)
        paste()
        return PASTED[self.language]
