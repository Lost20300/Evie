"""Music, volume, locking the screen and closing apps, run in code from Jean's own words."""

import ctypes
import re
import time
import uuid
from ctypes import POINTER, byref, c_float, c_int, c_ulong, c_void_p
from functools import partial
from typing import Callable

from .timers import spoken_number
from .tools import Confirmation
from .wake import REQUEST_END, REQUEST_START, normalize
from .window import close_window, find_windows, is_open

VOLUME_STEP = 10
# Long enough for an app to close, short enough not to feel like a wait.
CLOSE_WAIT_SECONDS = 1.0
NAMED_LEVELS = {"fond": 100, "max": 100, "maximum": 100, "moitie": 50, "half": 50, "zero": 0}
NEVER_CLOSES = {"toi", "toi meme", "yourself", "evie", "tout", "everything"}

# Windows' audio API is COM: objects reached through tables of numbered functions.
DEVICE_ENUMERATOR = "bcde0395-e52f-467c-8e3d-c4579291692e"
DEVICE_ENUMERATOR_API = "a95664d2-9614-4f35-a746-de8db63617e6"
ENDPOINT_VOLUME_API = "5cdf2c82-841e-4546-9722-0cf74078229a"
ALL_CONTEXTS = 23
SPEAKERS = 0
MEDIA_ROLE = 1
RELEASE, GET_DEFAULT_DEVICE, ACTIVATE = 2, 4, 3
SET_LEVEL, GET_LEVEL, SET_MUTE = 7, 9, 14


def _command(pattern: str) -> re.Pattern:
    return re.compile(REQUEST_START + rf"(?:{pattern})" + REQUEST_END, re.IGNORECASE)


_MUSIC = r"(?:la\s+musique|de\s+la\s+musique|la\s+chanson|la\s+vid[ée]o|le\s+morceau|the\s+music|music|the\s+song|the\s+video|the\s+track)"
_PLAYER = rf"(?:{_MUSIC}|spotify|youtube)"
_TRACK = r"(?:chanson|musique|piste|morceau|titre|vid[ée]o)"
_TRACK_EN = r"(?:song|track|one|video|music)"
_MOVE = r"(?:(?:passe|mets|va)\s+(?:[àa]\s+)?(?:la\s+|le\s+|au\s+)?)?"
_SOUND = r"(?:le\s+son|le\s+volume|son|volume|the\s+sound|the\s+volume|sound|the\s+music|la\s+musique)"

SET_VOLUME = _command(
    rf"(?:(?:mets?|r[èe]gle|baisse|monte|descends?|set|put|turn)\s+)?{_SOUND}\s+"
    r"(?:[àa]\s+|au\s+|to\s+|at\s+|sur\s+)?(?P<level>[\w-]+(?:\s[\w-]+)??)\s*(?:%|pour\s*cent|percent)?"
)
VOLUME_UP = _command(
    rf"(?:monte|augmente|hausse|remonte|raise|increase|turn\s+up|bring\s+up)\s+(?:un\s+peu\s+)?{_SOUND}(?:\s+un\s+peu)?|"
    rf"(?:turn|put)\s+(?:{_SOUND}|it)\s+up|(?:mets?\s+)?(?:un\s+peu\s+)?plus\s+fort|louder|volume\s+up"
)
VOLUME_DOWN = _command(
    rf"(?:baisse|diminue|r[ée]duis|descends?|lower|decrease|turn\s+down)\s+(?:un\s+peu\s+)?{_SOUND}(?:\s+un\s+peu)?|"
    rf"(?:turn|put)\s+(?:{_SOUND}|it)\s+down|(?:mets?\s+)?(?:un\s+peu\s+)?moins\s+fort|quieter|softer|volume\s+down"
)
MUTE = _command(rf"coupe\s+{_SOUND}|(?:mets?\s+)?(?:en\s+)?sourdine|mute(?:\s+{_SOUND})?")
UNMUTE = _command(
    rf"(?:remets?|r[ée]active)\s+{_SOUND}|enl[èe]ve\s+la\s+sourdine|unmute|(?:turn\s+)?(?:the\s+)?sound\s+(?:back\s+)?on"
)
PLAY_PAUSE = _command(
    rf"mets?\s+(?:{_PLAYER}\s+)?(?:en\s+)?pause|pause(?:\s+{_PLAYER})?|reprends?(?:\s+{_MUSIC})?|"
    rf"(?:mets?|joue|lance|relance|remets?|play|resume|arr[eê]te|stoppe?|stop)\s+{_MUSIC}|"
    r"play|resume|unpause"
)
NEXT_TRACK = _command(
    rf"{_MOVE}(?:{_TRACK}\s+)?suivante?|(?:skip|next)(?:\s+(?:the\s+|this\s+)?{_TRACK_EN})?|"
    rf"(?:play\s+)?the\s+next\s+{_TRACK_EN}|passe\s+(?:[çc]a|cette\s+{_TRACK})"
)
# Said while she has it paused to listen, these mean it should keep going.
WANTS_PLAYING = re.compile(r"\b(?:reprends?|relance|remets?|resume|unpause|play|joue|lance)\b", re.IGNORECASE)
PREVIOUS_TRACK = _command(
    rf"{_MOVE}(?:{_TRACK}\s+)?pr[ée]c[ée]dente?|previous(?:\s+{_TRACK_EN})?|"
    rf"(?:play\s+)?the\s+(?:previous|last)\s+{_TRACK_EN}|(?:go\s+)?back\s+(?:a|one)\s+{_TRACK_EN}|"
    rf"{_MOVE}(?:la\s+)?{_TRACK}\s+d['’]avant"
)
LOCK = _command(
    r"verrouille(?:\s+(?:l['’]ordi(?:nateur)?|le\s+pc|mon\s+pc|mon\s+ordi(?:nateur)?|l['’][ée]cran|(?:la|ma)\s+session))?|"
    r"lock(?:\s+(?:the\s+|my\s+)?(?:computer|pc|laptop|screen|session))?"
)
CLOSE = re.compile(
    REQUEST_START + r"(?:ferme|quitte|close|quit|exit)\s+"
    r"(?:l['’]appli(?:cation)?\s+|le\s+logiciel\s+|le\s+jeu\s+|the\s+(?:app|game)\s+|"
    r"the\s+|my\s+|mon\s+|ma\s+|la\s+|le\s+|les\s+|l['’]\s*)?(?P<name>.+?)" + REQUEST_END,
    re.IGNORECASE,
)

VOLUME_REPLY = {"en": "Volume at {}.", "fr": "Volume à {}."}
MUTED = {"en": "Muted.", "fr": "Son coupé."}
UNMUTED = {"en": "Sound's back on.", "fr": "Le son est revenu."}
MEDIA_REPLIES = {
    "media_play_pause": {"en": "OK.", "fr": "Ok."},
    "media_next": {"en": "Next one.", "fr": "Suivante."},
    "media_previous": {"en": "Previous one.", "fr": "Précédente."},
}
LOCKED = {"en": "Locked.", "fr": "Verrouillé."}
NOT_OPEN = {"en": "I don't see {} open.", "fr": "Je ne vois pas {} d'ouvert."}
CLOSED = {"en": "{} is closed.", "fr": "{} est fermé."}
STILL_OPEN = {
    "en": "{} is still open. It may be waiting for you to save something.",
    "fr": "{} est encore ouvert. Il attend peut-être que tu enregistres quelque chose.",
}


def _method(pointer: c_void_p, index: int, *argument_types) -> Callable:
    """Function number index of a COM object. The object itself goes first."""
    table = ctypes.cast(pointer, POINTER(POINTER(c_void_p))).contents
    return partial(ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, *argument_types)(table[index]), pointer)


def _with_volume_control(use: Callable[[c_void_p], object]) -> object:
    """Opens the volume of the default speakers or headphones, whichever Windows is using now."""
    ctypes.windll.ole32.CoInitialize(None)
    enumerator, device, volume = c_void_p(), c_void_p(), c_void_p()
    api = ctypes.create_string_buffer(uuid.UUID(ENDPOINT_VOLUME_API).bytes_le, 16)
    ctypes.oledll.ole32.CoCreateInstance(
        ctypes.create_string_buffer(uuid.UUID(DEVICE_ENUMERATOR).bytes_le, 16), None, ALL_CONTEXTS,
        ctypes.create_string_buffer(uuid.UUID(DEVICE_ENUMERATOR_API).bytes_le, 16), byref(enumerator),
    )
    try:
        _method(enumerator, GET_DEFAULT_DEVICE, c_int, c_int, POINTER(c_void_p))(SPEAKERS, MEDIA_ROLE, byref(device))
        _method(device, ACTIVATE, c_void_p, c_ulong, c_void_p, POINTER(c_void_p))(api, ALL_CONTEXTS, None, byref(volume))
        return use(volume)
    finally:
        for pointer in (volume, device, enumerator):
            if pointer:
                _method(pointer, RELEASE)()


def get_volume() -> int:
    def read(volume: c_void_p) -> int:
        level = c_float()
        _method(volume, GET_LEVEL, POINTER(c_float))(byref(level))
        return round(level.value * 100)

    return _with_volume_control(read)


def set_volume(percent: int) -> None:
    level = max(0, min(100, percent)) / 100
    _with_volume_control(lambda volume: _method(volume, SET_LEVEL, c_float, c_void_p)(level, None))


def set_mute(muted: bool) -> None:
    _with_volume_control(lambda volume: _method(volume, SET_MUTE, c_int, c_void_p)(int(muted), None))


def press_media_key(name: str) -> None:
    # Imported here so that plain text chat starts fast.
    from pynput import keyboard

    keyboard.Controller().tap(getattr(keyboard.Key, name))


def lock_computer() -> None:
    ctypes.windll.user32.LockWorkStation()


class Controls:
    def __init__(self, approve: Callable[[Confirmation], bool], aliases: dict[str, str] | None = None):
        self.approve = approve
        self.aliases = {normalize(said): name for said, name in (aliases or {}).items()}
        self.held = None  # set in voice mode, where she pauses the music to listen

    def handle(self, text: str, language: str) -> str | None:
        """Acts if this is a control request, and returns what she says. An empty reply means refused."""
        wanted = SET_VOLUME.match(text)
        level = self._level(wanted["level"]) if wanted else None
        if level is not None:
            return self._volume(level, language)
        if VOLUME_UP.match(text):
            return self._volume(get_volume() + VOLUME_STEP, language)
        if VOLUME_DOWN.match(text):
            return self._volume(get_volume() - VOLUME_STEP, language)
        if MUTE.match(text):
            set_mute(True)
            return MUTED[language]
        if UNMUTE.match(text):
            set_mute(False)
            return UNMUTED[language]
        for pattern, key in (
            (PLAY_PAUSE, "media_play_pause"), (NEXT_TRACK, "media_next"), (PREVIOUS_TRACK, "media_previous"),
        ):
            if pattern.match(text):
                if key == "media_play_pause" and self.held and self.held.holding:
                    # She already paused it to hear him, and this key is a toggle:
                    # pressing it now would start the music he just asked her to stop.
                    if not WANTS_PLAYING.search(text):
                        self.held.forget()
                else:
                    press_media_key(key)
                return MEDIA_REPLIES[key][language]
        if LOCK.match(text):
            lock_computer()
            return LOCKED[language]
        closing = CLOSE.match(text)
        if closing and normalize(closing["name"]).replace("-", " ") not in NEVER_CLOSES:
            return self._close(closing["name"], language)
        return None

    @staticmethod
    def _level(said: str) -> int | None:
        said = normalize(said).strip()
        level = NAMED_LEVELS.get(said, spoken_number(said))
        return level if level is not None and 0 <= level <= 100 else None

    @staticmethod
    def _volume(level: int, language: str) -> str:
        """Reads the level back, so she reports what Windows really did."""
        set_volume(level)
        set_mute(False)
        return VOLUME_REPLY[language].format(get_volume())

    def _close(self, said: str, language: str) -> str:
        name = self.aliases.get(normalize(said), said)
        windows = find_windows(name)
        if not windows:
            return NOT_OPEN[language].format(name)
        if not self.approve(Confirmation(f"Close {name}", spoken=name, closing=True)):
            return ""
        for window in windows:
            close_window(window)
        time.sleep(CLOSE_WAIT_SECONDS)
        replies = STILL_OPEN if any(is_open(window) for window in windows) else CLOSED
        return replies[language].format(name)
