"""Plays songs and albums in the Apple Music app, run in code from Jean's own words.

Apple has no way to control its Windows app, and its music API needs a paid developer
account. So there are two pieces: Apple's public search finds the song with no key,
and apple_music.ps1 presses the app's real buttons. Windows then says what's actually
playing, so she only says it worked if it did.

Titles come from outside this computer. They are spoken, but never kept in the chat
or her memory, and they reach the script as data, never as code.
"""

import base64
import json
import os
import re
import subprocess
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .config import MusicConfig
from .wake import REQUEST_END, REQUEST_START, normalize

SEARCH_URL = "https://itunes.apple.com/search"
SCRIPT_FILE = Path(__file__).with_name("apple_music.ps1")
# Asking for a few hides results Apple filters out afterwards, and the best isn't always first.
RESULTS = 25
# How much of what he said has to be in the title and artist, so "mets ça ailleurs" isn't a song.
MIN_COVERAGE = 0.6
EXTRA_SECONDS = 25  # the app's other steps, on top of waiting for the page

_SURE_VERBS = (
    r"play(?:\s+me)?|put\s+on|listen\s+to|i\s+want\s+to\s+(?:hear|listen\s+to)|"
    r"joue(?:-moi)?|jouer|fais(?:-moi)?\s+[ée]couter|je\s+veux\s+[ée]couter"
)
_MAYBE_VERBS = r"mets(?:-moi)?|met|mettre"
_APP = r"\s+(?:on|in|sur|dans)\s+apple\s*music"
PLAY = re.compile(
    REQUEST_START + rf"(?:(?P<sure>{_SURE_VERBS})|(?P<maybe>{_MAYBE_VERBS})|(?P<other>lance|start))\s+"
    rf"(?P<what>.+?)(?P<app>{_APP})?" + REQUEST_END,
    re.IGNORECASE,
)
AMOUNT = re.compile(
    r"^(?:some\s+|a\s+bit\s+of\s+|un\s+peu\s+de\s+|un\s+peu\s+d['’]\s*|du\s+|de\s+la\s+|de\s+l['’]\s*|des\s+)",
    re.IGNORECASE,
)
KIND = re.compile(
    r"^(?:the\s+)?(?:song|track)\s+|^(?:la\s+chanson|le\s+morceau|le\s+titre|la\s+musique\s+de|la\s+chanson\s+de)\s+",
    re.IGNORECASE,
)
ALBUM = re.compile(r"^(?:the\s+album|album|l['’]\s*album)\s+", re.IGNORECASE)
PLAYLIST = re.compile(r"\b(?:play\s?lists?|listes?\s+de\s+lecture|my\s+library|ma\s+biblioth[èe]que|mes\s+favoris)\b", re.IGNORECASE)
NOT_MUSIC = re.compile(
    r"^(?:[àa]\s|au\s|aux\s|en\s|ce\s|cet\s|cette\s|ces\s|[çc]a\b|it\b|this\b|that\b|me\b|moi\b|"
    r"something\b|quelque\s+chose\b|a\s+game\b|un\s+jeu\b|le\s+fichier\b|les\s+fichiers\b|le\s+son\b|le\s+volume\b|"
    r"un\s|une\s)",
    re.IGNORECASE,
)
# Words that join a title to an artist. Apple finds nothing if they're left in.
JOINING_WORDS = re.compile(r"\b(?:by|par|de)\b", re.IGNORECASE)
SMALL_WORDS = {"a", "an", "and", "by", "de", "du", "et", "feat", "ft", "la", "le", "les", "of", "par", "the"}
# Not part of a song's name, so it mustn't count against the original version.
FEATURING = re.compile(r"[(\[](?:feat|ft|with|avec)\b[^)\]]*[)\]]", re.IGNORECASE)

PLAYING = {"en": "Playing {} by {}.", "fr": "Je mets {} de {}."}
PLAYING_ALBUM = {"en": "Playing the album {} by {}.", "fr": "Je mets l'album {} de {}."}
NOT_FOUND = {"en": "I couldn't find {} on Apple Music.", "fr": "Je n'ai pas trouvé {} sur Apple Music."}
NOT_STARTED = {
    "en": "I found {}, but Apple Music didn't start it.",
    "fr": "J'ai trouvé {}, mais Apple Music ne l'a pas lancé.",
}
NO_INTERNET = {"en": "I couldn't reach Apple Music's search.", "fr": "Je n'arrive pas à joindre la recherche d'Apple Music."}
NO_PLAYLISTS = {
    "en": "I can play songs and albums, but not your own playlists yet.",
    "fr": "Je peux mettre des chansons et des albums, mais pas encore tes listes de lecture.",
}


@dataclass(frozen=True)
class Request:
    what: str
    album: bool
    sure: bool


@dataclass(frozen=True)
class Found:
    link: str
    title: str
    artist: str
    album: str
    number: int  # 0 for a whole album


def parse_play(text: str) -> Request | None:
    match = PLAY.match(text)
    if not match or (match["other"] and not match["app"]):
        return None  # "lance Discord" is an app, unless he says Apple Music
    what = AMOUNT.sub("", match["what"])
    album = ALBUM.search(what)
    if album:
        what = what[album.end():]
    what = KIND.sub("", what)
    if not what or NOT_MUSIC.search(what):
        return None
    return Request(what, bool(album), bool(match["sure"] or match["app"]))


def plain_words(text: str) -> set[str]:
    return set(re.findall(r"\w+", normalize(text))) - SMALL_WORDS


def best_match(results: list[dict], wanted: str, name_field: str = "trackName") -> dict | None:
    """Apple often ranks a remix or a live version first, so his words decide.

    A title with words he didn't say loses, and ties keep Apple's order. If he only
    said an artist's name, that artist wins over a song with the same name.
    """
    words = plain_words(wanted)
    if not words or not results:
        return None

    def fit(result: dict) -> tuple[float, bool, int]:
        title = plain_words(FEATURING.sub(" ", result.get(name_field, "")))
        artist = plain_words(result.get("artistName", ""))
        found = words & (title | artist)
        just_artist = words == artist
        return len(found) / len(words), just_artist, 0 if just_artist else -len(title - words)

    best = max(results, key=fit)
    return best if fit(best)[0] >= MIN_COVERAGE else None


def search(what: str, entity: str, country: str, timeout: float) -> list[dict]:
    query = urllib.parse.urlencode({
        "term": " ".join(JOINING_WORDS.sub(" ", what).split()), "media": "music", "entity": entity,
        "limit": RESULTS, "country": country,
    })
    with urllib.request.urlopen(f"{SEARCH_URL}?{query}", timeout=timeout) as reply:
        return json.load(reply)["results"]


def to_found(result: dict, album: bool, country: str) -> Found:
    """The link is built from numbers, so nothing Apple sends can become a command."""
    if album:
        link = f"music://music.apple.com/{country}/album/{int(result['collectionId'])}"
        title, number = "", 0
    else:
        link = f"music://music.apple.com/{country}/song/{int(result['trackId'])}"
        title, number = result["trackName"], int(result["trackNumber"])
    # The app leaves this off the page.
    name = re.sub(r" - (?:Single|EP)$", "", result["collectionName"])
    return Found(link, title, result["artistName"], name, number)


def start(found: Found, wait_seconds: float) -> bool:
    """True only if Windows says the right song is playing."""
    script = SCRIPT_FILE.read_text(encoding="utf-8")
    # Encoded, so no quoting can go wrong and no execution policy applies.
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    environment = {
        **os.environ, "EVIE_LINK": found.link, "EVIE_TITLE": found.title, "EVIE_NUMBER": str(found.number),
        "EVIE_ARTIST": found.artist, "EVIE_ALBUM": found.album, "EVIE_WAIT": str(wait_seconds),
    }
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
            env=environment, capture_output=True, text=True, timeout=wait_seconds + EXTRA_SECONDS,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.stdout.strip() == "playing"


class Music:
    def __init__(self, config: MusicConfig):
        self.config = config

    def request(self, text: str) -> Request | None:
        return parse_play(text) if self.config.enabled else None

    def play(self, request: Request, language: str) -> str | None:
        """Plays it, and returns what she says. None means it wasn't really a music request."""
        if PLAYLIST.search(request.what):
            return NO_PLAYLISTS[language]
        country = self.config.country
        entity, field = ("album", "collectionName") if request.album else ("song", "trackName")
        try:
            result = best_match(search(request.what, entity, country, self.config.timeout_seconds), request.what, field)
        except (OSError, ValueError, KeyError):
            return NO_INTERNET[language] if request.sure else None
        if result is None:
            return NOT_FOUND[language].format(request.what) if request.sure else None
        found = to_found(result, request.album, country)
        name = found.album if request.album else found.title
        # Just after it opens, the app shows the song before it can play it.
        if not (start(found, self.config.wait_seconds) or start(found, self.config.wait_seconds)):
            return NOT_STARTED[language].format(name)
        return (PLAYING_ALBUM if request.album else PLAYING)[language].format(name, found.artist)
