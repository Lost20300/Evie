"""Asks Jean to approve an action. Anything but a clear yes counts as no."""

import re
from typing import Any, Callable

import numpy as np

from .tools import Confirmation
from .wake import normalize

KEYBOARD_YES = {"y", "yes", "o", "oui"}
HIGH_RISK_YES = {"yes", "oui"}
VOICE_YES = {
    "oui", "ouais", "yes", "yeah", "yep", "yup", "sure", "confirme", "confirm", "vas-y", "go ahead", "do it",
    "d'accord", "bien sur",
}
# People rarely stop at "yes", but anything else in the reply, like "but", means it wasn't one.
POLITE_WORDS = {
    "please", "thanks", "thank", "you", "merci", "s'il", "te", "plait", "it", "close", "ferme", "fermer", "do", "go",
    "ahead", "vas-y", "le", "la", "ca", "ferme-le", "ferme-la",
}
# Too easily said in passing for a command, but closing an app is only clicking X.
EASY_YES = {"ok", "okay"}
VOICE_TIMEOUT_SECONDS = 15
# Past this she can't say it all, and agreeing to the first half of a command proves nothing.
MAX_READ_OUT_CHARS = 200

ASK = {
    "en": "I need your OK for this. It's on your screen. Yes or no?",
    "fr": "J'ai besoin de ton accord. C'est sur ton écran. Oui ou non ?",
}
ASK_READ_OUT = {
    "en": "I need your OK for this: {}. Yes or no?",
    "fr": "J'ai besoin de ton accord pour ça : {}. Oui ou non ?",
}
TOO_LONG_TO_READ = {
    "en": "That's too long to read out, so I can't ask by voice. Use the typed chat for that one.",
    "fr": "C'est trop long à lire à voix haute. Passe par le chat écrit pour ça.",
}
ASK_NAMED = {
    "en": "Should I start {}? Yes or no?",
    "fr": "Je lance {} ? Oui ou non ?",
}
ASK_CLOSE = {
    "en": "Should I close {}? Yes or no?",
    "fr": "Je ferme {} ? Oui ou non ?",
}
KEYBOARD_ONLY = {
    "en": "That's too risky to approve by voice. Use the typed chat for that one.",
    "fr": "C'est trop risqué pour un accord à la voix. Passe par le chat écrit pour ça.",
}


def is_yes(text: str, easy: bool = False) -> bool:
    """The whole reply must be a yes, so "oui mais non" or a long sentence isn't one."""
    words = re.findall(r"[\w'-]+", normalize(text))
    accepted = VOICE_YES | EASY_YES if easy else VOICE_YES
    if " ".join(words) in accepted:
        return True
    return bool(words) and words[0] in accepted and all(word in POLITE_WORDS for word in words[1:])


def show(action: Confirmation) -> None:
    label = "HIGH RISK, NEEDS YOUR OK" if action.high_risk else "NEEDS YOUR OK"
    print(f"\n[{label}] {action.description}", flush=True)


def confirm_by_keyboard(action: Confirmation) -> bool:
    show(action)
    try:
        if action.high_risk:
            return input('Type "yes" to allow it: ').strip().lower() in HIGH_RISK_YES
        return input("Allow it? [y/N] ").strip().lower() in KEYBOARD_YES
    except (EOFError, KeyboardInterrupt):
        return False


class VoiceConfirmer:
    """Evie asks out loud, then one listen decides. Silence or noise means no."""

    def __init__(
        self,
        speaker: Any,
        transcriber: Any,
        listen: Callable[[float], np.ndarray | None],
        on_show: Callable[[str], None] | None = None,
    ):
        self.speaker = speaker
        self.transcriber = transcriber
        self.listen = listen
        self.on_show = on_show

    def say(self, messages: dict[str, str]) -> None:
        language = self.speaker.language
        self.speaker.finish()
        self.speaker.begin(language)
        self.speaker.feed(messages[language])
        self.speaker.finish()
        self.speaker.begin(language)

    def __call__(self, action: Confirmation) -> bool:
        show(action)
        if self.on_show:
            self.on_show(action.description)
        if action.high_risk:
            self.say(KEYBOARD_ONLY)
            print("Refused: high risk commands need the keyboard.", flush=True)
            return False
        if action.spoken:
            question = ASK_CLOSE if action.closing else ASK_NAMED
            self.say({language: text.format(action.spoken) for language, text in question.items()})
        elif self.on_show:
            self.say(ASK)
        elif len(action.description) > MAX_READ_OUT_CHARS:
            self.say(TOO_LONG_TO_READ)
            print("Refused: too long to read out.", flush=True)
            return False
        else:
            # Nothing on screen, so her voice has to say what the yes is for.
            self.say({language: text.format(action.description) for language, text in ASK_READ_OUT.items()})
        audio = self.listen(VOICE_TIMEOUT_SECONDS)
        answer = "" if audio is None else self.transcriber.transcribe(audio).text
        approved = is_yes(answer, easy=action.closing)
        print(f"Heard {answer!r}: {'approved' if approved else 'not approved'}.", flush=True)
        return approved
