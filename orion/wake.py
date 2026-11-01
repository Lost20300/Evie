"""Decides whether a transcribed sentence was meant for Evie."""

import re
import unicodedata

from .config import PROJECT_ROOT

# Words that can come before her name: "Hey Evie", "Dis Evie", "OK Evie".
GREETINGS = {"hey", "hi", "hello", "ok", "okay", "yo", "salut", "bonjour", "coucou", "dis", "eh", "he", "allo"}


# What can surround a command, for the patterns that recognize one in Jean's words.
REQUEST_START = (
    r"^\s*(?:(?:hey|ok|okay|salut|dis|yo)\s*,?\s+)?(?:evie\s*[,:.!]?\s*)?"
    r"(?:(?:please|s['’]il te pla[iî]t|est-ce que tu peux|peux-tu|tu peux|can you|could you|would you)\s*,?\s*)?"
)
REQUEST_END = r"(?:\s*,?\s*(?:please|s['’]il te pla[iî]t|merci|thanks|thank you|evie))*\s*[.!?]*\s*$"

HEARD_NAMES_FILE = PROJECT_ROOT / "heard_names.txt"
# A call of her name fits in this, silence around it included.
SHORT_CALL_SECONDS = 2.0
# Words that only get her attention, unlike a greeting she would answer.
CALLING_WORDS = {"hey", "ok", "okay", "yo", "dis", "eh", "he"}
# Words that show a name is being talked about rather than called.
TALKING_ABOUT = {"to", "with", "about", "for", "from", "and", "at", "a", "avec", "pour", "de", "et", "chez", "que"}


def normalize(text: str) -> str:
    """Lowercases and removes accents, so "Évie" and "evie" are the same word."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def is_name_only(text: str, wake_words: list[str]) -> bool:
    """True for "Evie" or "Hey Evie" alone. "Salut Evie" is a greeting, so she answers it."""
    words = re.findall(r"[\w'-]+", normalize(text))
    names = {normalize(word) for word in wake_words}
    return bool(words) and words[-1] in names and all(word in CALLING_WORDS for word in words[:-1])


def is_addressed(text: str, wake_words: list[str]) -> bool:
    """True for "Evie, ...", "Hey Evie, ..." and "..., Evie?", not for a passing mention."""
    words = re.findall(r"[\w'-]+", normalize(text))
    names = {normalize(word) for word in wake_words}
    for position, word in enumerate(words[:3]):
        if word in names:
            return True
        if word not in GREETINGS:
            break
    # Her name at the end also counts ("Tu peux m'aider, Evie ?"), unless it's only
    # being talked about ("I was talking to Evie"). Whisper often drops the comma.
    return len(words) > 1 and words[-1] in names and words[-2] not in TALKING_ABOUT


def spoken_name(text: str) -> str | None:
    """What Whisper wrote for a call of her name: the last word of one or two."""
    words = re.findall(r"[\w'-]+", normalize(text))
    return words[-1] if 0 < len(words) <= 2 else None


def read_heard_names() -> list[str]:
    if not HEARD_NAMES_FILE.exists():
        return []
    return [name for name in HEARD_NAMES_FILE.read_text(encoding="utf-8").split() if name]


def save_heard_names(names: list[str]) -> None:
    merged = sorted(set(read_heard_names()) | set(names))
    HEARD_NAMES_FILE.write_text("\n".join(merged) + "\n", encoding="utf-8")


class Attention:
    """Tracks whether Evie is in a conversation, so Jean needn't repeat her name.

    near_names are spellings Whisper produces for her name. They only count on a
    short clip of one or two words, where the risk of a false wake is a mere "Oui ?".
    """

    def __init__(self, wake_words: list[str], follow_up_seconds: float, near_names: list[str] | None = None):
        self.wake_words = wake_words
        self.near_names = near_names or []
        self.follow_up_seconds = follow_up_seconds
        self.listening_until = 0.0

    def names_for(self, seconds: float) -> list[str]:
        return self.wake_words + self.near_names if seconds <= SHORT_CALL_SECONDS else self.wake_words

    def hears(self, text: str, now: float, seconds: float = 99.0) -> bool:
        return now < self.listening_until or is_addressed(text, self.names_for(seconds))

    def called(self, text: str, seconds: float = 99.0) -> bool:
        return is_name_only(text, self.names_for(seconds))

    def answered(self, now: float) -> None:
        self.listening_until = now + self.follow_up_seconds

    def awake(self, now: float) -> bool:
        return now < self.listening_until
