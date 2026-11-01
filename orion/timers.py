"""Timers and reminders. Python keeps the time, so she can't invent it or lose track of it."""

import json
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path

from .config import PROJECT_ROOT
from .wake import REQUEST_START, normalize

TIMERS_FILE = PROJECT_ROOT / "timers.json"
# A longer message is a conversation about timers, not a command.
MAX_COMMAND_WORDS = 25

SMALL_NUMBERS = {
    "un": 1, "une": 1, "one": 1, "deux": 2, "two": 2, "trois": 3, "three": 3, "quatre": 4, "four": 4,
    "cinq": 5, "five": 5, "six": 6, "sept": 7, "seven": 7, "huit": 8, "eight": 8, "neuf": 9, "nine": 9,
}
TEENS = {
    "dix": 10, "ten": 10, "onze": 11, "eleven": 11, "douze": 12, "twelve": 12, "treize": 13,
    "thirteen": 13, "quatorze": 14, "fourteen": 14, "quinze": 15, "fifteen": 15, "seize": 16,
    "sixteen": 16, "dix sept": 17, "seventeen": 17, "dix huit": 18, "eighteen": 18, "dix neuf": 19,
    "nineteen": 19,
}
TENS = {
    "vingt": 20, "twenty": 20, "trente": 30, "thirty": 30, "quarante": 40, "forty": 40,
    "cinquante": 50, "fifty": 50, "soixante": 60, "sixty": 60,
}
NUMBERS = {**SMALL_NUMBERS, **TEENS, **TENS}
for _tens_word, _tens in TENS.items():
    for _word, _value in SMALL_NUMBERS.items():
        NUMBERS[f"{_tens_word} {_word}"] = _tens + _value
        NUMBERS[f"{_tens_word} et {_word}"] = _tens + _value

# "un" and "one" wait for a unit, since "un" is usually just the word "a".
_ARTICLES = {"un", "une", "one"}
NUMBER_WORD = re.compile(
    r"\b(" + "|".join(sorted(set(NUMBERS) - _ARTICLES, key=len, reverse=True)) + r")\b"
)
_UNIT = r"(?:h|hrs?|heures?|hours?|min|mins|mn|minutes?|s|sec|secs|secondes?|seconds?)"
ARTICLE = re.compile(rf"\b(?:une?|an?|one)\b(?=\s+{_UNIT}\b)")
HALF_HOUR = re.compile(r"\bdemie? heure\b|\bhalf (?:an )?hour\b")
QUARTER_HOUR = re.compile(r"\b(?:(\d+) )?quarts? d.heure\b|\b(?:a )?quarter (?:of an )?hour\b")
AND_A_HALF = re.compile(rf"(\d+)\s*({_UNIT})\s+(?:et demie?|and a half)\b")
HOURS_AND_MINUTES = re.compile(r"(\d+)\s*(?:h|heures?|hours?)\s*(\d{1,2})\b(?!\s*(?:m|s))")
MINUTES_AND_SECONDS = re.compile(r"(\d+)\s*(?:min|mins|mn|minutes?)\s*(\d{1,2})\b(?!\s*(?:h|m|s))")
DURATION_PART = re.compile(rf"(\d+)\s*({_UNIT})\b")
SECONDS_IN = {"h": 3600, "m": 60, "s": 1}

_WORD = r"[\w'’-]+"
_LONG_UNIT = r"(?:heures?|hours?|minutes?|mins?|mn|secondes?|seconds?)"
RELATIVE_TIME = (
    rf"\b(?:dans|in|d['’]ici)\s+(?:{_WORD}\s+){{0,4}}?(?:{_WORD}\s*)?{_LONG_UNIT}\b"
    r"(?:\s+(?:et\s+demie?|and\s+a\s+half))?(?:\s+\d{1,2}\b)?"
    r"|\b(?:dans|in)\s+\d+\s*h(?:\s*\d{1,2})?\b"
)
_PART_OF_DAY = r"(?:\s+(?:du\s+matin|du\s+soir|de\s+l['’]apr[èe]s[- ]midi))?"
CLOCK_TIME = (
    r"\b(?:at|[àa]|vers)\s+(?:midi|minuit|noon|midnight"
    r"|\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?"
    rf"|\d{{1,2}}\s*h(?:eures?)?(?:\s*\d{{2}})?{_PART_OF_DAY}"
    rf"|{_WORD}\s+heures?(?:\s*\d{{2}})?{_PART_OF_DAY}"
    rf"|(?:\d{{1,2}}|{_WORD})\s*[ap]\.?m\.?)\b\.?"
    r"|\bat\s+\d{1,2}\b"
)
CLOCK_NUMBERS = re.compile(
    r"(\d{1,2})(?:\s*(?:heures?|h|:)\s*(\d{2})?)?\s*(a\.?m|p\.?m|du matin|du soir|de l.apres midi)?"
)
TIMER_WORD = r"(?:minuteurs?|timers?|compte[- ][àa][- ]rebours|countdown)"
ANY_TIMER_WORD = rf"(?:{TIMER_WORD}|rappels?|reminders?)"
SET_VERB = (
    r"(?:mets?|mettre|lance|d[ée]marre|programme|r[èe]gle|set|start|put on|create|make)\b"
    r"[\s-]*(?:moi\s+)?"
)
SET_TIMER = re.compile(
    REQUEST_START + rf"(?P<verb>{SET_VERB})?(?:(?:un|une|a|an|the|le|mon|my)\s+)?"
    rf"(?:[\w-]+\s+){{0,3}}?{TIMER_WORD}\b",
    re.IGNORECASE,
)
REMINDER = re.compile(
    REQUEST_START + rf"(?:(?:{RELATIVE_TIME}|{CLOCK_TIME})\s*,?\s*)?"
    r"(?:rappelle[- ]moi|fais[- ]moi penser|remind me|pr[ée]viens[- ]moi|alert me|"
    r"r[ée]veille[- ]moi|wake me(?: up)?)\b\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
ASKS_FOR_REMINDER = re.compile(r"^(?:de\s|d['’]|to\s)", re.IGNORECASE)
LABEL_START = re.compile(r"^\W*(?:de\s+|d['’]|to\s+|that\s+|que\s+|qu['’]|about\s+|of\s+)", re.IGNORECASE)
CANCEL = re.compile(
    REQUEST_START + r"(?:annule|arr[eê]te|stoppe?|supprime|enl[eè]ve|efface|cancel|stop|delete|remove|clear)"
    r"[\s-]+(?:moi\s+)?(?P<all>tou(?:te)?s\s+les\s+|all(?:\s+(?:of\s+)?(?:the|my))?\s+|mes\s+|les\s+)?"
    rf"(?:le\s+|la\s+|mon\s+|ma\s+|the\s+|my\s+|ce\s+|that\s+|this\s+)?{ANY_TIMER_WORD}\b",
    re.IGNORECASE,
)
CHECK = re.compile(
    r"\bcombien de temps\b.*\b(?:reste|restant|minuteur|timer|rappel)\b|\bil (?:me |nous )?reste combien\b|"
    r"\bhow (?:long|much time)\b.*\b(?:left|remaining|timer)\b|\btime left\b|"
    rf"\bquels? (?:sont )?(?:mes )?{ANY_TIMER_WORD}|\b(?:what|which)(?: are)?(?: my)? {ANY_TIMER_WORD}|"
    rf"\blist (?:my )?{ANY_TIMER_WORD}",
    re.IGNORECASE,
)
MENTIONS_TIMER = re.compile(rf"\b{ANY_TIMER_WORD}\b", re.IGNORECASE)

TIMER_SET = {"en": "Timer set for {}.", "fr": "Minuteur de {} lancé."}
REMINDER_IN = {"en": "OK, I'll remind you in {}.", "fr": "Ok, je te le rappelle dans {}."}
REMINDER_AT = {"en": "OK, I'll remind you at {}.", "fr": "Ok, je te le rappelle à {}."}
REMINDER_TOMORROW = {"en": "OK, I'll remind you tomorrow at {}.", "fr": "Ok, je te le rappelle demain à {}."}
HOW_LONG = {
    "en": "For how long? Say it like: 5 minute timer.",
    "fr": "Pour combien de temps ? Dis par exemple : minuteur de 5 minutes.",
}
WHEN = {
    "en": "When should I remind you? Say it like: remind me in 20 minutes to call Mum.",
    "fr": "Je te le rappelle quand ? Dis par exemple : rappelle-moi dans 20 minutes d'appeler maman.",
}
TIME_LEFT = {"en": "{}: {} left.", "fr": "{} : il reste {}."}
MORE_AFTER = {"en": " Plus {} more after that.", "fr": " Plus {} autres après."}
NOTHING_RUNNING = {"en": "There's no timer running.", "fr": "Il n'y a aucun minuteur en cours."}
CANCELLED = {"en": "Cancelled: {}.", "fr": "Annulé : {}."}
ALL_CANCELLED = {"en": "All cancelled.", "fr": "Tout est annulé."}
TIMER_DONE = {"en": "Time's up! Your timer for {} is done.", "fr": "C'est l'heure ! Ton minuteur de {} est fini."}
REMINDER_DONE = {"en": "Reminder: {}.", "fr": "Rappel : {}."}
TIMER_NAME = {"en": "timer for {}", "fr": "minuteur de {}"}
UNIT_NAMES = {"en": ("hour", "minute", "second"), "fr": ("heure", "minute", "seconde")}


def spoken_number(word: str) -> int | None:
    """The value of "trente", "twenty five" or "40"."""
    word = normalize(word).replace("-", " ").strip()
    return int(word) if word.isdigit() else NUMBERS.get(word)


def parse_duration(text: str) -> int | None:
    """Seconds in "5 minutes", "1h30", "une demi-heure" or "an hour and a half"."""
    text = NUMBER_WORD.sub(lambda m: str(NUMBERS[m[1]]), normalize(text).replace("-", " "))
    text = HALF_HOUR.sub("30 min", text)
    text = QUARTER_HOUR.sub(lambda m: f"{int(m[1] or 1) * 15} min", text)
    text = ARTICLE.sub("1", text)
    text = AND_A_HALF.sub(lambda m: f"{m[1]} {m[2]} {'30 min' if m[2][0] == 'h' else '30 s'}", text)
    text = HOURS_AND_MINUTES.sub(r"\1 h \2 min", text)
    text = MINUTES_AND_SECONDS.sub(r"\1 min \2 s", text)
    total = sum(int(amount) * SECONDS_IN[unit[0]] for amount, unit in DURATION_PART.findall(text))
    return total or None


def next_time(now: datetime, hour: int, minute: int) -> datetime:
    when = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return when if when > now else when + timedelta(days=1)


def parse_clock(text: str, now: datetime) -> datetime | None:
    """When "à 15 h" or "at 3 pm" next comes round. With no am or pm, whichever comes first."""
    text = NUMBER_WORD.sub(lambda m: str(NUMBERS[m[1]]), normalize(text).replace("-", " "))
    if re.search(r"(?<!apres )\b(?:midi|noon)\b", text):
        return next_time(now, 12, 0)
    if re.search(r"\b(?:minuit|midnight)\b", text):
        return next_time(now, 0, 0)
    match = CLOCK_NUMBERS.search(text)
    if not match:
        return None
    hour, minute, part = int(match[1]), int(match[2] or 0), (match[3] or "").replace(".", "")
    if hour > 23 or minute > 59:
        return None
    if part in ("pm", "du soir") or part.startswith("de l"):
        hours = [hour % 12 + 12]
    elif part in ("am", "du matin"):
        hours = [hour % 12]
    elif 0 < hour <= 12:
        hours = [hour % 12, hour % 12 + 12]
    else:
        hours = [hour]
    return min(next_time(now, option, minute) for option in hours)


def say_duration(seconds: float, language: str) -> str:
    hours, rest = divmod(round(seconds), 3600)
    minutes, left = divmod(rest, 60)
    amounts = zip((hours, minutes, 0 if hours else left), UNIT_NAMES[language])
    return " ".join(f"{amount} {unit}{'s' if amount > 1 else ''}" for amount, unit in amounts if amount)


def say_clock(when: datetime, language: str) -> str:
    if language == "en":
        return when.strftime("%I:%M %p").lstrip("0")
    return f"{when.hour} h {when.minute:02}" if when.minute else f"{when.hour} h"


@dataclass
class Timer:
    end: float
    seconds: int
    label: str | None
    language: str

    def name(self, language: str) -> str:
        if self.label:
            return self.label
        return TIMER_NAME[language].format(say_duration(self.seconds, language))

    def alert(self) -> str:
        if self.label:
            return REMINDER_DONE[self.language].format(self.label)
        return TIMER_DONE[self.language].format(say_duration(self.seconds, self.language))


class Timers:
    """Saved to a file, so a reminder survives a restart and rings late rather than never."""

    def __init__(self, path: Path = TIMERS_FILE):
        self.path = path
        self.running = self._load()

    def _load(self) -> list[Timer]:
        try:
            return [Timer(**row) for row in json.loads(self.path.read_text(encoding="utf-8"))]
        except (OSError, ValueError, TypeError):
            return []

    def _save(self) -> None:
        rows = [asdict(timer) for timer in self.running]
        self.path.write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")

    def add(self, seconds: float, label: str | None, language: str, now: float) -> None:
        self.running.append(Timer(now + seconds, round(seconds), label, language))
        self.running.sort(key=lambda timer: timer.end)
        self._save()

    def ring(self, now: float | None = None) -> list[tuple[str, str]]:
        """Takes out every timer that has finished, as (what to say, language)."""
        now = time.time() if now is None else now
        due = [timer for timer in self.running if timer.end <= now]
        if not due:
            return []
        self.running = [timer for timer in self.running if timer.end > now]
        self._save()
        return [(timer.alert(), timer.language) for timer in due]

    def handle(self, text: str, language: str, now: datetime | None = None) -> str | None:
        """Acts if this is about a timer, and returns what she says."""
        if len(text.split()) > MAX_COMMAND_WORDS:
            return None
        now = now or datetime.now()
        if CHECK.search(text):
            return self._time_left(text, language, now)
        cancel = CANCEL.match(text)
        if cancel:
            return self._cancel(bool(cancel["all"]), language)
        reminder = REMINDER.match(text)
        if reminder:
            return self._remind(text, reminder["rest"], language, now)
        timer = SET_TIMER.match(text)
        if not timer:
            return None
        seconds = parse_duration(text)
        if seconds:
            self.add(seconds, None, language, now.timestamp())
            return TIMER_SET[language].format(say_duration(seconds, language))
        return HOW_LONG[language] if timer["verb"] else None

    def _remind(self, text: str, rest: str, language: str, now: datetime) -> str | None:
        clock = re.search(CLOCK_TIME, text, re.IGNORECASE)
        relative = re.search(RELATIVE_TIME, text, re.IGNORECASE)
        when = parse_clock(clock[0], now) if clock and not relative else None
        seconds = (when - now).total_seconds() if when else parse_duration(relative[0]) if relative else None
        if not seconds:
            # "Rappelle-moi ce qu'on a dit" is a question for her, not a reminder.
            return WHEN[language] if ASKS_FOR_REMINDER.match(rest) else None
        label = re.sub(rf"{RELATIVE_TIME}|{CLOCK_TIME}", " ", rest, flags=re.IGNORECASE)
        label = LABEL_START.sub("", " ".join(label.split())).strip(" .,!?:;")
        self.add(seconds, label or None, language, now.timestamp())
        if not when:
            return REMINDER_IN[language].format(say_duration(seconds, language))
        reply = REMINDER_AT if when.date() == now.date() else REMINDER_TOMORROW
        return reply[language].format(say_clock(when, language))

    def _time_left(self, text: str, language: str, now: datetime) -> str | None:
        if not self.running:
            return NOTHING_RUNNING[language] if MENTIONS_TIMER.search(text) else None
        soonest = self.running[0]
        left = say_duration(max(1, soonest.end - now.timestamp()), language)
        name = soonest.name(language)
        reply = TIME_LEFT[language].format(name[0].upper() + name[1:], left)
        others = len(self.running) - 1
        return reply + MORE_AFTER[language].format(others) if others else reply

    def _cancel(self, every: bool, language: str) -> str:
        if not self.running:
            return NOTHING_RUNNING[language]
        if every:
            self.running = []
            self._save()
            return ALL_CANCELLED[language]
        timer = self.running.pop(0)
        self._save()
        return CANCELLED[language].format(timer.name(language))
