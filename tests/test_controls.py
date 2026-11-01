import pytest

from orion.controls import MEDIA_REPLIES, Controls
from orion.tools import Confirmation
from orion.window import AppWindow


class FakeComputer:
    def __init__(self, monkeypatch):
        self.volume = 50
        self.muted = False
        self.keys = []
        self.locked = False
        self.windows = {}
        self.closed = []
        self.stays_open = False
        for name in ("get_volume", "set_volume", "set_mute", "press_media_key", "lock_computer",
                     "find_windows", "close_window", "is_open"):
            monkeypatch.setattr(f"orion.controls.{name}", getattr(self, name))
        monkeypatch.setattr("orion.controls.time.sleep", lambda seconds: None)

    def get_volume(self):
        return self.volume

    def set_volume(self, percent):
        self.volume = max(0, min(100, percent))

    def set_mute(self, muted):
        self.muted = muted

    def press_media_key(self, name):
        self.keys.append(name)

    def lock_computer(self):
        self.locked = True

    def find_windows(self, name):
        return self.windows.get(name.lower(), [])

    def close_window(self, window):
        self.closed.append(window)

    def is_open(self, window):
        return self.stays_open


@pytest.fixture
def computer(monkeypatch):
    return FakeComputer(monkeypatch)


@pytest.fixture
def controls():
    return Controls(lambda action: True, {"calculator": "Calculatrice", "paramètres": "Settings"})


@pytest.mark.parametrize("said, level", [
    ("mets le son à 30", 30), ("Evie, mets le volume à 30.", 30), ("volume à trente", 30), ("volume 30", 30),
    ("set the volume to 30 percent", 30), ("turn the volume to 30", 30), ("mets le son à 30 %", 30),
    ("mets le son à trente-cinq", 35), ("mets le son à fond", 100), ("set the volume to max", 100),
    ("règle le son sur 0", 0),
])
def test_setting_an_exact_volume(computer, controls, said, level):
    assert controls.handle(said, "fr") == f"Volume à {level}."
    assert computer.volume == level


@pytest.mark.parametrize("said, level", [
    ("monte le son", 60), ("monte un peu le son", 60), ("plus fort", 60), ("louder", 60), ("turn it up", 60),
    ("turn up the volume", 60), ("volume up", 60), ("baisse le son", 40), ("baisse un peu le son", 40),
    ("moins fort", 40), ("quieter", 40), ("turn it down", 40), ("lower the volume", 40), ("volume down", 40),
])
def test_turning_it_up_or_down_reports_the_real_level(computer, controls, said, level):
    assert controls.handle(said, "fr") == f"Volume à {level}."


def test_the_volume_stops_at_the_limits(computer, controls):
    computer.volume = 95
    assert controls.handle("plus fort", "en") == "Volume at 100."


def test_changing_the_volume_ends_a_mute(computer, controls):
    computer.muted = True
    controls.handle("monte le son", "fr")
    assert not computer.muted


@pytest.mark.parametrize("said", ["coupe le son", "mets en sourdine", "sourdine", "mute", "mute the sound"])
def test_muting(computer, controls, said):
    assert controls.handle(said, "fr") and computer.muted


@pytest.mark.parametrize("said", ["remets le son", "enlève la sourdine", "unmute", "turn the sound back on"])
def test_unmuting(computer, controls, said):
    computer.muted = True
    assert controls.handle(said, "fr") and not computer.muted


@pytest.mark.parametrize("said, key", [
    ("pause", "media_play_pause"), ("mets pause", "media_play_pause"), ("mets en pause", "media_play_pause"),
    ("mets la musique en pause", "media_play_pause"), ("pause Spotify", "media_play_pause"),
    ("arrête la musique", "media_play_pause"), ("reprends la musique", "media_play_pause"),
    ("play", "media_play_pause"), ("play the music", "media_play_pause"), ("resume", "media_play_pause"),
    ("chanson suivante", "media_next"), ("passe à la suivante", "media_next"), ("suivant", "media_next"),
    ("next", "media_next"), ("next song", "media_next"), ("skip", "media_next"), ("skip this song", "media_next"),
    ("chanson précédente", "media_previous"), ("previous track", "media_previous"),
    ("go back a song", "media_previous"), ("la chanson d'avant", "media_previous"),
])
def test_music_keys(computer, controls, said, key):
    assert controls.handle(said, "en") == MEDIA_REPLIES[key]["en"]
    assert computer.keys == [key]


@pytest.mark.parametrize("said", [
    "verrouille l'ordi", "Evie, verrouille mon PC.", "verrouille", "verrouille l'écran", "lock the computer",
    "lock my screen", "lock",
])
def test_locking(computer, controls, said):
    assert controls.handle(said, "fr") and computer.locked


@pytest.mark.parametrize("said", [
    "lance Spotify", "play Apex", "joue à Apex", "ouvre Discord", "quelle heure est-il", "le son est bizarre",
    "mets le son", "explique la pause café", "next time remind me", "ferme-toi", "ferme toi", "close yourself",
    "ferme Evie", "le volume d'un cube", "lock in", "what does mute mean",
])
def test_other_requests_are_left_alone(computer, controls, said):
    assert controls.handle(said, "fr") is None
    assert computer.keys == [] and not computer.locked and computer.volume == 50


def discord():
    return AppWindow(1, "#général - Discord", "discord")


@pytest.mark.parametrize("said", [
    "ferme Discord", "Evie, ferme Discord.", "quitte Discord", "close Discord", "quit Discord",
    "ferme l'application Discord", "close the app Discord",
])
def test_closing_an_app(computer, controls, said):
    computer.windows["discord"] = [discord()]
    assert controls.handle(said, "fr") == "Discord est fermé."
    assert computer.closed == computer.windows["discord"]


def test_she_asks_before_closing(computer):
    asked = []
    computer.windows["discord"] = [discord()]
    Controls(lambda action: asked.append(action) or True).handle("ferme Discord", "fr")
    assert asked == [Confirmation("Close Discord", spoken="Discord", closing=True)]


def test_a_refused_close_closes_nothing(computer):
    computer.windows["discord"] = [discord()]
    assert Controls(lambda action: False).handle("ferme Discord", "fr") == ""
    assert computer.closed == []


def test_an_app_that_is_not_open_is_not_a_question(computer):
    asked = []
    reply = Controls(lambda action: asked.append(action)).handle("ferme Discord", "fr")
    assert reply == "Je ne vois pas Discord d'ouvert." and asked == []


def test_she_says_so_when_an_app_stays_open(computer, controls):
    computer.windows["discord"] = [discord()]
    computer.stays_open = True
    assert "encore ouvert" in controls.handle("ferme Discord", "fr")


def test_everyday_names_work_for_closing(computer, controls):
    computer.windows["calculatrice"] = [AppWindow(2, "Calculatrice", "calculatorapp")]
    computer.windows["settings"] = [AppWindow(3, "Settings", "systemsettings")]
    assert "fermé" in controls.handle("ferme calculator", "fr")
    assert "fermé" in controls.handle("ferme les paramètres", "fr")


def test_a_misheard_app_name_still_closes_the_app(computer):
    computer.windows["discord"] = [discord()]
    assert Controls(lambda action: True, {"du score": "Discord"}).handle("ferme du score", "fr") == "Discord est fermé."
