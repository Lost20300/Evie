import threading

import numpy as np
import pytest

from orion.config import TTSConfig
from orion.tts import KokoroEngine, SentenceSplitter, Speaker, clean_for_speech, guess_language


def split(*chunks):
    splitter = SentenceSplitter()
    sentences = []
    for chunk in chunks:
        sentences += splitter.feed(chunk)
    return sentences, splitter.flush()


def test_sentences_come_out_as_they_finish():
    assert split("Hello the", "re! How are", " you? Fine") == (["Hello there!", "How are you?"], "Fine")


def test_french_spacing_before_punctuation():
    assert split("Salut ! Ça va ? ")[0] == ["Salut !", "Ça va ?"]


def test_decimals_and_file_names_do_not_end_a_sentence():
    assert split("It's 3.5 GB in notes.docx today. Next")[0] == ["It's 3.5 GB in notes.docx today."]


def test_abbreviations_do_not_end_a_sentence():
    assert split("Use a list, e.g. a stack. Done")[0] == ["Use a list, e.g. a stack."]


def test_i_am_is_not_an_abbreviation():
    assert split("Yes I am. Next")[0] == ["Yes I am."]


def test_long_sentences_are_spoken_from_their_last_pause():
    first = "So the folder on your desktop has quite a lot of different things in it, "
    sentences, rest = split(first, "and then some more words after that")
    assert sentences == [first.strip()] and rest == "and then some more words after that"


def test_numbers_with_commas_are_not_pauses():
    text = "The total for this whole project is going to be about 12,000 dollars in the end of it all"
    assert split(text) == ([], text)


def test_code_blocks_are_never_spoken():
    sentences, rest = split("Look. ```py\nprint('a. b. c. ')\n", "x = 1\n``` That's it. ")
    assert sentences == ["Look.", "That's it."] and rest == ""


def test_unfinished_code_block_is_dropped():
    assert split("Look. ```py\nprint('hi'). ") == (["Look."], "")


def test_cleaning_removes_what_a_voice_should_not_read():
    assert clean_for_speech("**Salut** Jean 😄 voir https://x.ca/a `code`") == "Salut Jean  voir  code"
    assert clean_for_speech("- first item") == "first item"
    assert clean_for_speech("## Title") == "Title"


def test_file_names_are_said_like_a_person_would():
    assert clean_for_speech("Open budget_q4.pptx now") == "Open budget q4.pptx now"
    assert clean_for_speech(r"It's in C:\Users\bapti\Desktop\report.pdf today") == "It's in report.pdf today"
    assert clean_for_speech("Check ~/Desktop/Orion please") == "Check Orion please"
    assert clean_for_speech("folders like .pytest_cache/, .venv/ and models/") == "folders like pytest cache, venv and models"


def test_ordinary_slashes_and_numbers_are_left_alone():
    assert clean_for_speech("Use TCP/IP and/or UDP") == "Use TCP/IP and/or UDP"
    assert clean_for_speech("It costs 3.5 dollars") == "It costs 3.5 dollars"


def test_language_guess():
    assert guess_language("What is the capital of France?", "fr") == "en"
    assert guess_language("Je pense que tu as raison.", "en") == "fr"
    assert guess_language("Salut !", "fr") == "fr"
    assert guess_language("OK", "en") == "en"


class FakeEngine:
    def __init__(self):
        self.calls = []

    def synthesize(self, text, language):
        self.calls.append((text, language))
        return np.zeros(4, dtype=np.float32), 24000


class FakePlayer:
    def __init__(self, on_play=None):
        self.played = 0
        self.on_play = on_play
        self.stopped = False

    def play(self, audio, rate):
        self.played += 1
        if self.on_play:
            self.on_play()

    def stop(self):
        self.stopped = True


def test_every_sentence_is_spoken_in_order_with_its_language():
    engine = FakeEngine()
    player = FakePlayer()
    speaker = Speaker(engine, player)
    speaker.begin("fr")
    speaker.feed("Salut toi ! Je pense que tu as raison. ")
    speaker.feed("And the rest is in English")
    speaker.finish()
    assert engine.calls == [
        ("Salut toi !", "fr"),
        ("Je pense que tu as raison.", "fr"),
        ("And the rest is in English", "en"),
    ]
    assert player.played == 3


class FakeKokoro:
    def __init__(self):
        self.calls = []

    def get_voice_style(self, name):
        return {"a": np.array([1.0, 0.0]), "b": np.array([0.0, 1.0])}[name]

    def create(self, text, voice, speed, lang):
        self.calls.append((voice, lang))
        return np.zeros(4, dtype=np.float32), 24000


def engine_with(**settings):
    engine = KokoroEngine.__new__(KokoroEngine)
    engine.config = TTSConfig(**settings)
    engine.kokoro = FakeKokoro()
    return engine


def test_a_plain_voice_is_passed_by_name():
    engine = engine_with(voices={"en": "a", "fr": "b"})
    engine.synthesize("hi", "en")
    assert engine.kokoro.calls == [("a", "en-us")]


def test_a_blend_mixes_voices_by_weight():
    engine = engine_with(voices={"en": "a:0.7+b:0.3", "fr": "b"})
    assert engine.voice("en").tolist() == [0.7, 0.3]


def test_a_british_accent_can_be_set():
    engine = engine_with(voices={"en": "a", "fr": "b"}, accents={"en": "en-gb"})
    engine.synthesize("hi", "en")
    assert engine.kokoro.calls == [("a", "en-gb")]


def test_long_replies_stop_and_point_to_the_screen():
    engine = FakeEngine()
    speaker = Speaker(engine, FakePlayer(), max_spoken_chars=30)
    speaker.begin("fr")
    speaker.feed("Je pense que tu as raison sur ce point. Une autre phrase ici. Et une dernière. ")
    speaker.finish()
    assert engine.calls == [
        ("Je pense que tu as raison sur ce point.", "fr"),
        ("Le reste est sur ton écran.", "fr"),
    ]


def test_the_limit_resets_for_each_reply():
    engine = FakeEngine()
    speaker = Speaker(engine, FakePlayer(), max_spoken_chars=10)
    for _ in range(2):
        speaker.begin("en")
        speaker.feed("This is a long sentence. ")
        speaker.finish()
    assert [text for text, _ in engine.calls].count("This is a long sentence.") == 2


def test_empty_or_emoji_only_replies_stay_silent():
    engine = FakeEngine()
    speaker = Speaker(engine, FakePlayer())
    speaker.begin("en")
    speaker.feed("😄 ")
    speaker.finish()
    assert engine.calls == []


def test_stop_drops_everything_still_waiting():
    release = threading.Event()
    engine = FakeEngine()
    player = FakePlayer(on_play=lambda: release.wait(2))
    speaker = Speaker(engine, player)
    speaker.begin("en")
    speaker.feed("One. Two. Three. Four. ")
    speaker.stop()
    release.set()
    speaker.feed("Five. ")
    speaker.finish()
    assert player.stopped and player.played <= 1
    assert ("Five.", "en") not in engine.calls


def test_a_new_reply_works_after_a_stop():
    player = FakePlayer()
    speaker = Speaker(FakeEngine(), player)
    speaker.begin("en")
    speaker.stop()
    speaker.begin("en")
    speaker.feed("Hello again. ")
    speaker.finish()
    assert player.played == 1


def test_a_voice_failure_does_not_end_the_chat():
    class BrokenEngine:
        def synthesize(self, text, language):
            raise RuntimeError("boom")

    speaker = Speaker(BrokenEngine(), FakePlayer())
    speaker.begin("en")
    speaker.feed("Hello. ")
    speaker.finish()


@pytest.mark.parametrize("said", ["Oui", "Non merci", "Bonne nuit", "Pourquoi pas", "Je veux dormir"])
def test_short_french_is_still_french(said):
    assert guess_language(said, "en") == "fr"


@pytest.mark.parametrize("said", ["Evie", "OK", "Regina", "Evie, what time is it?", "Heavy Mute", "AI"])
def test_unclear_or_english_stays_english(said):
    assert guess_language(said, "en") == "en"
