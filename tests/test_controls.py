import pytest

from orion.config import load_config
from orion.confirm import is_yes
from orion.controls import MEDIA_REPLIES, Controls
from orion.tools import Confirmation
from orion.window import AppWindow, find_windows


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


def never_asked(action):
    raise AssertionError(f"she asked about {action}")


def test_an_app_he_names_closes_without_asking(computer):
    computer.windows["discord"] = [discord()]
    assert Controls(never_asked).handle("ferme Discord", "fr") == "Discord est fermé."


def test_it_after_naming_an_app_closes_without_asking(computer):
    controls = Controls(never_asked)
    assert controls.handle("close Discord", "en") == "I don't see Discord open."
    computer.windows["discord"] = [discord()]
    assert controls.handle("It's open, just close it", "en") == "Discord is closed."


def test_several_named_apps_close_without_asking(computer):
    computer.windows["discord"] = [discord()]
    computer.windows["chrome"] = [AppWindow(6, "News - Google Chrome", "chrome")]
    assert Controls(never_asked).handle("close Discord and Chrome", "en")
    assert len(computer.closed) == 2


def test_his_setting_brings_the_question_back(computer):
    asked = []
    computer.windows["discord"] = [discord()]
    Controls(lambda action: asked.append(action) or True, ask_before_closing=True).handle("ferme Discord", "fr")
    assert asked == [Confirmation("Close Discord", spoken="Discord", closing=True)]


def test_a_refused_close_closes_nothing(computer):
    computer.windows["discord"] = [discord()]
    assert Controls(lambda action: False, ask_before_closing=True).handle("ferme Discord", "fr") == ""
    assert computer.closed == []


def test_she_still_asks_when_she_has_to_guess(computer, word_open):
    asked = []
    controls = Controls(lambda action: asked.append(action.spoken) or False)
    assert controls.handle("close this", "en") == ""
    assert asked == ["Word"] and computer.closed == []


def test_it_with_nothing_said_before_is_a_guess_too(computer, word_open):
    assert Controls(lambda action: False).handle("close it", "en") == ""
    assert computer.closed == []


def test_she_still_asks_about_a_name_in_a_longer_sentence(computer):
    """"I told him, close Chrome" may only be a story."""
    asked = []
    computer.windows["chrome"] = [AppWindow(6, "News - Google Chrome", "chrome")]
    assert Controls(lambda action: asked.append(action.spoken) or False).handle("I told him, close Chrome", "en") == ""
    assert asked == ["Chrome"] and computer.closed == []


def test_closing_asks_nothing_in_her_settings():
    assert load_config().system.confirm_before_closing is False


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


@pytest.mark.parametrize("said", [
    "Evie, close the Discord app.", "Evie, close Discord for me.", "Evie, close my Discord.", "Evie, kill Discord.",
    "Evie, shut down Discord.", "Evie, tu peux fermer Discord ?", "Evie, peux-tu fermer Discord ?",
    "Evie, ferme Discord pour moi.", "Evie, quitter Discord.",
])
def test_the_ways_he_really_says_it(computer, controls, said):
    computer.windows["discord"] = [discord()]
    assert controls.handle(said, "en") == "Discord is closed."


@pytest.mark.parametrize("said", ["It's open, just close Discord", "That sounds good, close Discord", "Good. Can you close Discord"])
def test_the_end_of_a_longer_sentence_counts(computer, controls, said):
    computer.windows["discord"] = [discord()]
    assert controls.handle(said, "en") == "Discord is closed."


def test_a_longer_sentence_about_something_else_is_left_alone(computer, controls):
    assert controls.handle("I think I should just quit my job", "en") is None


@pytest.mark.parametrize("said", ["close it", "It's open, just close it", "close that", "ferme ça", "ferme-le", "close them"])
def test_it_means_the_app_they_were_talking_about(computer, controls, said):
    assert controls.handle("close Apple Music", "en") == "I don't see Apple Music open."
    computer.windows["apple music"] = [AppWindow(4, "Apple Music", "applemusic")]
    assert controls.handle(said, "en") == "Apple Music is closed."


@pytest.fixture
def word_open(monkeypatch):
    window = AppWindow(5, "Report.docx - Word", "winword")
    monkeypatch.setattr("orion.controls.active_window", lambda: window)
    return window


@pytest.mark.parametrize("said", [
    "close this", "close this window", "close this app", "close the window", "ferme cette fenêtre",
    "ferme la fenêtre", "ferme cette application", "ferme l'application",
])
def test_this_means_the_app_in_front(computer, controls, word_open, said):
    assert controls.handle(said, "en") == "Word is closed."
    assert computer.closed == [word_open]


def test_it_with_nothing_said_before_means_the_app_in_front(computer, controls, word_open):
    assert controls.handle("close it", "en") == "Word is closed."


def test_this_never_closes_her_own_window(computer, controls, monkeypatch):
    monkeypatch.setattr("orion.controls.active_window", lambda: None)
    assert controls.handle("close this", "en") == "I don't see what to close."
    assert computer.closed == []


@pytest.mark.parametrize("said", ["Evie, shut down the computer.", "ferme l'ordi", "close my PC", "close my laptop"])
def test_the_computer_itself_is_never_an_app_to_close(computer, controls, said):
    assert controls.handle(said, "en") is None


def test_she_says_so_when_there_is_nothing_to_close(computer, controls, monkeypatch):
    monkeypatch.setattr("orion.controls.active_window", lambda: None)
    assert controls.handle("It's open, just close it", "en") == "I don't see what to close."


def test_several_apps_in_one_sentence(computer, controls):
    computer.windows["discord"] = [discord()]
    computer.windows["chrome"] = [AppWindow(6, "News - Google Chrome", "chrome")]
    assert controls.handle("close Discord and Chrome", "en") == "Discord and Chrome is closed."
    assert len(computer.closed) == 2


def test_an_app_with_and_in_its_name_stays_one_app(computer, controls):
    computer.windows["command and conquer"] = [AppWindow(7, "Command and Conquer", "cnc")]
    assert controls.handle("close Command and Conquer", "en") == "Command and Conquer is closed."


def test_an_app_titled_with_an_invisible_space_is_found(monkeypatch):
    """Apple Music's title has a non-breaking space, which is why she said it wasn't open."""
    window = AppWindow(8, "Apple\xa0Music", "applemusic")
    monkeypatch.setattr("orion.window.app_windows", lambda: [window])
    assert find_windows("Apple Music") == [window]
    assert find_windows("apple music") == [window]


def test_a_title_alone_is_enough_with_the_same_invisible_space(monkeypatch):
    window = AppWindow(9, "Apple\xa0Music", "somethingelse")
    monkeypatch.setattr("orion.window.app_windows", lambda: [window])
    assert find_windows("Apple Music") == [window]


@pytest.mark.parametrize("said", [
    "Yes.", "Yes please.", "Yes, close it.", "Yes, do it.", "Yep.", "Yup.", "Sure.", "Do it.", "Go ahead.", "Yes, go ahead.",
    "Oui.", "Oui, s'il te plaît.", "Oui, ferme.", "Oui, ferme-le.", "Oui merci.", "Ouais.", "Vas-y.", "D'accord.", "Bien sûr.",
])
def test_natural_answers_count_as_yes(said):
    assert is_yes(said)


@pytest.mark.parametrize("said", [
    "No.", "Non.", "Yes but not now.", "Oui mais non.", "Yes no.", "I don't know.", "Maybe.", "Yes, what was that?", "", "Thank you.",
])
def test_anything_else_is_still_no(said):
    assert not is_yes(said)


def test_ok_only_counts_for_closing_an_app():
    assert is_yes("OK.", easy=True) and is_yes("Okay, close it.", easy=True)
    assert not is_yes("OK.") and not is_yes("Okay.")


def test_a_misheard_app_name_still_closes_the_app(computer):
    computer.windows["discord"] = [discord()]
    assert Controls(lambda action: True, {"du score": "Discord"}).handle("ferme du score", "fr") == "Discord est fermé."
