import json
from io import BytesIO
from pathlib import Path

import pytest

from orion import music as music_module
from orion.agent import MUSIC_LOG, Agent
from orion.config import MusicConfig, load_config
from orion.llm import LLMReply
from orion.music import (
    SCRIPT_FILE, Found, Music, Request, best_match, parse_play, plain_words, search, start, to_found,
)
from orion.tools import Tool, ToolRegistry
from orion.tools.system import OpenAppArgs, build_system_tools

SONG = {
    "trackId": 111, "collectionId": 222, "trackName": "Blinding Lights", "artistName": "The Weeknd",
    "collectionName": "After Hours", "trackNumber": 9,
}


def song(title, artist="The Weeknd", **extra):
    return {**SONG, "trackName": title, "artistName": artist, **extra}


@pytest.mark.parametrize("said, what", [
    ("Evie, play Bohemian Rhapsody.", "Bohemian Rhapsody"),
    ("play bohemian rhapsody by queen", "bohemian rhapsody by queen"),
    ("Evie, can you play Blinding Lights please?", "Blinding Lights"),
    ("Evie, play me some Drake.", "Drake"),
    ("Evie, put on Shape of You.", "Shape of You"),
    ("Evie, listen to Stromae.", "Stromae"),
    ("I want to hear Daft Punk", "Daft Punk"),
    ("Evie, joue Alors on danse.", "Alors on danse"),
    ("Evie, joue-moi du Stromae.", "Stromae"),
    ("Evie, fais-moi écouter Ninho.", "Ninho"),
    ("je veux écouter de la Céline Dion", "Céline Dion"),
    ("Evie, play the song Hello.", "Hello"),
    ("Evie, play Bohemian Rhapsody on Apple Music.", "Bohemian Rhapsody"),
    ("Evie, joue Alors on danse sur Apple Music.", "Alors on danse"),
    ("Evie, lance Alors on danse sur Apple Music.", "Alors on danse"),
])
def test_what_he_asks_for_is_understood(said, what):
    request = parse_play(said)
    assert request.what == what and request.sure and not request.album


@pytest.mark.parametrize("said, what", [
    ("Evie, mets Bohemian Rhapsody.", "Bohemian Rhapsody"),
    ("Evie, mets du Ninho.", "Ninho"),
    ("Evie, mets la chanson Alors on danse.", "Alors on danse"),
    ("mets-moi Shape of You", "Shape of You"),
])
def test_mets_is_only_music_if_a_song_fits(said, what):
    request = parse_play(said)
    assert request.what == what and not request.sure


@pytest.mark.parametrize("said, what", [
    ("Evie, play the album After Hours.", "After Hours"),
    ("Evie, mets l'album Cheese de Stromae.", "Cheese de Stromae"),
    ("joue l’album Jefe", "Jefe"),
])
def test_albums_are_understood(said, what):
    request = parse_play(said)
    assert request.what == what and request.album


@pytest.mark.parametrize("said", [
    "Evie, what time is it?",
    "Evie, lance Discord.",
    "Evie, start the timer.",
    "Evie, joue à Minecraft.",
    "Evie, mets ce fichier dans le dossier.",
    "Evie, mets ça ailleurs.",
    "Evie, mets à jour Windows.",
    "Evie, mets une alarme.",
    "Evie, mets le son.",
    "Evie, listen to me.",
    "Evie, play something.",
    "Evie, play a game.",
    "Evie, how do you play chess?",
])
def test_other_requests_are_left_alone(said):
    assert parse_play(said) is None


def test_his_words_beat_apples_order():
    results = [song("Blinding Lights (Remix)"), song("Blinding Lights")]
    assert best_match(results, "blinding lights the weeknd")["trackName"] == "Blinding Lights"


def test_a_guest_artist_doesnt_count_against_the_original():
    results = [song("Starboy (Live)"), song("Starboy (feat. Daft Punk)")]
    assert best_match(results, "starboy the weeknd")["trackName"] == "Starboy (feat. Daft Punk)"


def test_a_version_he_names_is_the_one_he_gets():
    results = [song("Hello"), song("Hello (Live)")]
    assert best_match(results, "hello live")["trackName"] == "Hello (Live)"


def test_ties_keep_apples_order():
    results = [song("Hello", "Adele"), song("Hello", "Lionel Richie")]
    assert best_match(results, "hello")["artistName"] == "Adele"


def test_the_artist_counts_as_a_match():
    assert best_match([song("Alors on danse", "Stromae")], "alors on danse stromae")


def test_an_artists_name_means_the_artist():
    results = [song("Ninho", "Ivan Conti"), song("Jefe", "Ninho"), song("Lettre à une femme", "Ninho")]
    assert best_match(results, "Ninho")["trackName"] == "Jefe"


def test_accents_dont_matter():
    assert best_match([song("Papaoutai", "Stromae"), song("Déjà vu", "Céline")], "deja vu celine")["trackName"] == "Déjà vu"


def test_a_poor_match_is_no_match():
    assert best_match([song("Love Story", "Taylor Swift")], "range mes photos dans le dossier") is None


def test_nothing_to_compare_is_no_match():
    assert best_match([], "hello") is None and best_match([song("x")], "the") is None


def test_small_words_are_ignored():
    assert plain_words("The Song of Love") == {"song", "love"}


def test_the_search_leaves_out_words_that_join_a_title_to_an_artist(monkeypatch):
    asked = []

    def fake_open(url, timeout):
        asked.append(url)
        return BytesIO(json.dumps({"results": [SONG]}).encode())

    monkeypatch.setattr("orion.music.urllib.request.urlopen", fake_open)
    assert search("Alors on danse de Stromae", "song", "ca", 6) == [SONG]
    assert "term=Alors+on+danse+Stromae" in asked[0] and "country=ca" in asked[0] and "entity=song" in asked[0]


def test_a_song_link_is_built_from_its_number_only():
    found = to_found({**SONG, "trackId": "111"}, False, "ca")
    assert found == Found("music://music.apple.com/ca/song/111", "Blinding Lights", "The Weeknd", "After Hours", 9)


def test_a_title_cant_become_part_of_the_link():
    with pytest.raises(ValueError):
        to_found({**SONG, "trackId": "1; Remove-Item C:\\"}, False, "ca")


def test_an_album_link():
    found = to_found({**SONG, "collectionName": "Cheese - Single"}, True, "ca")
    assert found.link == "music://music.apple.com/ca/album/222"
    assert found.title == "" and found.number == 0 and found.album == "Cheese"


def test_titles_reach_the_script_only_as_data(monkeypatch):
    seen = {}

    def fake_run(command, env, **kwargs):
        seen.update(env=env, command=command)
        return type("Done", (), {"stdout": "playing\n"})()

    monkeypatch.setattr("orion.music.subprocess.run", fake_run)
    title = "'; Remove-Item C:\\ -Recurse; '"
    assert start(Found("music://x", title, "Artist", "Album", 1), 15) is True
    assert seen["env"]["EVIE_TITLE"] == title
    assert title not in " ".join(seen["command"])


def test_the_script_never_builds_code_from_a_title():
    script = SCRIPT_FILE.read_text(encoding="utf-8")
    assert "Invoke-Expression" not in script and "iex " not in script
    assert "SendKeys" not in script and "mouse_event" not in script and "SetCursorPos" not in script


def test_the_script_only_presses_a_menu_entry_it_recognizes():
    """That menu can also change his library, so position alone must never be enough."""
    assert "$PLAY_NEXT" in SCRIPT_FILE.read_text(encoding="utf-8")


@pytest.mark.parametrize("output, playing", [
    ("playing\n", True), ("not-playing\n", False), ("no-song\n", False), ("", False),
])
def test_only_a_confirmed_song_counts(monkeypatch, output, playing):
    monkeypatch.setattr("orion.music.subprocess.run", lambda *args, **kwargs: type("Done", (), {"stdout": output})())
    assert start(Found("music://x", "t", "a", "b", 1), 15) is playing


def test_a_stuck_app_counts_as_failed(monkeypatch):
    def stuck(*args, **kwargs):
        raise music_module.subprocess.TimeoutExpired("powershell", 1)

    monkeypatch.setattr("orion.music.subprocess.run", stuck)
    assert start(Found("music://x", "t", "a", "b", 1), 15) is False


@pytest.fixture
def played(monkeypatch):
    calls = []
    monkeypatch.setattr("orion.music.search", lambda what, entity, country, timeout: [SONG])
    monkeypatch.setattr("orion.music.start", lambda found, wait: calls.append(found) or True)
    return calls


def test_she_says_what_is_really_playing(played):
    reply = Music(MusicConfig()).play(Request("blinding lights", False, True), "en")
    assert reply == "Playing Blinding Lights by The Weeknd." and len(played) == 1


def test_she_says_it_in_french_too(played):
    assert "Blinding Lights" in Music(MusicConfig()).play(Request("blinding lights", False, True), "fr")


def test_she_admits_when_it_didnt_start(monkeypatch, played):
    monkeypatch.setattr("orion.music.start", lambda found, wait: False)
    reply = Music(MusicConfig()).play(Request("blinding lights", False, True), "en")
    assert "didn't start" in reply and "Playing" not in reply


def test_she_tries_again_when_the_app_has_only_just_opened(monkeypatch, played):
    tries = []
    monkeypatch.setattr("orion.music.start", lambda found, wait: tries.append(found) or len(tries) == 2)
    assert "Playing" in Music(MusicConfig()).play(Request("blinding lights", False, True), "en") and len(tries) == 2


def test_a_clear_request_with_no_match_says_so(monkeypatch):
    monkeypatch.setattr("orion.music.search", lambda *args: [])
    assert "couldn't find" in Music(MusicConfig()).play(Request("zzz", False, True), "en")


def test_mets_with_no_match_goes_on_to_the_model(monkeypatch):
    monkeypatch.setattr("orion.music.search", lambda *args: [])
    assert Music(MusicConfig()).play(Request("le bureau en ordre", False, False), "fr") is None


def test_no_internet_is_said_plainly(monkeypatch):
    def offline(*args):
        raise OSError("offline")

    monkeypatch.setattr("orion.music.search", offline)
    assert "reach" in Music(MusicConfig()).play(Request("hello", False, True), "en")


@pytest.mark.parametrize("what", ["my workout playlist", "ma playlist du matin", "my library"])
def test_she_is_honest_about_playlists(played, what):
    assert "playlists" in Music(MusicConfig()).play(Request(what, False, True), "en") and played == []


def test_it_can_be_turned_off():
    assert Music(MusicConfig(enabled=False)).request("Evie, play Hello.") is None


def test_the_store_setting_must_be_two_letters():
    with pytest.raises(ValueError):
        MusicConfig(country="ca/../x")


def test_it_is_on_in_her_settings():
    assert load_config().music.enabled and load_config().music.country == "ca"


class FakeLLM:
    def __init__(self):
        self.calls = 0

    def chat(self, messages, schemas, on_text=None):
        self.calls += 1
        return LLMReply("The model answered.", [])


def agent_with(music, tools=None, memory=None):
    return Agent(FakeLLM(), tools or ToolRegistry([]), "prompt", memory=memory, music=music)


class FakeMusic:
    def __init__(self, reply="Playing Evil Title by Bad Artist."):
        self.reply = reply
        self.played = []

    def request(self, text):
        return parse_play(text)

    def play(self, request, language):
        self.played.append(request.what)
        return self.reply


def test_music_needs_no_model():
    music = FakeMusic()
    agent = agent_with(music)
    assert agent.ask("Evie, play Hello.") == "Playing Evil Title by Bad Artist."
    assert agent.llm.calls == 0 and music.played == ["Hello"]


def test_apples_titles_stay_out_of_the_chat():
    agent = agent_with(FakeMusic())
    agent.ask("Evie, play Hello.")
    kept = json.dumps(agent.messages)
    assert "Evil Title" not in kept and MUSIC_LOG in kept


def test_apples_titles_stay_out_of_her_memory():
    logged = []

    class FakeMemory:
        def log_exchange(self, text, reply):
            logged.append(reply)

        def __getattr__(self, name):
            return lambda *args, **kwargs: []

    agent = agent_with(FakeMusic(), memory=FakeMemory())
    agent.ask("Evie, play Hello.")
    assert logged == [MUSIC_LOG]


def test_a_new_song_waits_while_she_says_its_name():
    calls = []
    agent = agent_with(FakeMusic())
    agent.on_music_started = lambda: calls.append(True)
    agent.ask("Evie, play Hello.")
    assert calls == [True]


def test_when_it_isnt_music_the_model_answers():
    music = FakeMusic(reply=None)
    agent = agent_with(music)
    assert agent.ask("Evie, mets le bureau en ordre.") == "The model answered."


def installed(*names):
    return ToolRegistry([Tool("open_app", "", OpenAppArgs, lambda args: "Opened.", None, lambda name: name in names)])


def test_a_game_he_owns_stays_a_game():
    music = FakeMusic()
    agent = agent_with(music, installed("Minecraft"))
    agent.ask("Evie, play Minecraft.")
    assert music.played == []


def test_a_song_isnt_mistaken_for_a_game():
    music = FakeMusic()
    agent_with(music, installed("Minecraft")).ask("Evie, play Rain.")
    assert music.played == ["Rain"]


@pytest.mark.parametrize("said, known", [
    ("Minecraft", True), ("apex", True), ("Apex Legends", True), ("Rain", False), ("Legends", False), ("mine", False),
])
def test_only_whole_words_from_the_start_of_a_name_count(monkeypatch, said, known):
    config = load_config().system.model_copy(update={"app_aliases": {}, "games": []})
    monkeypatch.setattr(
        "orion.tools.system.discover_apps",
        lambda timeout: {"Minecraft": "a", "Apex Legends": "b", "Rainbow Six Siege": "c"},
    )
    tool = next(tool for tool in build_system_tools(config) if tool.name == "open_app")
    assert tool.recognizes(said) is known


def test_the_launcher_files_exist():
    assert Path(SCRIPT_FILE).exists()
