import pytest

from orion.dictation import CANCELLED, NOTHING_HEARD, PASTED, STARTED, Dictation


@pytest.fixture
def pasted(monkeypatch):
    calls = []
    monkeypatch.setattr("orion.dictation.to_clipboard", calls.append)
    monkeypatch.setattr("orion.dictation.paste", lambda: calls.append("pasted"))
    return calls


def started(language="fr"):
    dictation = Dictation()
    dictation.handle("dictée", language)
    return dictation


@pytest.mark.parametrize("said", [
    "dictée", "Evie, dictée.", "prends en dictée", "commence la dictée", "lance une dictée", "transcris",
    "commence la transcription", "transcribe", "Evie, transcribe.", "start dictation", "take dictation",
    "start transcribing", "Hey Evie, can you start dictation?",
])
def test_starting(said):
    dictation = Dictation()
    assert dictation.handle(said, "fr") == STARTED["fr"] and dictation.active


@pytest.mark.parametrize("said", [
    "qu'est-ce qu'une dictée", "ouvre Word", "transcribe this file for me", "explain dictation",
])
def test_other_requests_are_left_alone(said):
    dictation = Dictation()
    assert dictation.handle(said, "fr") is None and not dictation.active


def test_phrases_join_up_and_paste_at_the_end(pasted):
    dictation = started()
    assert dictation.hear("Bonjour à tous.") is None
    assert dictation.hear("Voici mon rapport.") is None
    assert dictation.hear("stop dictée") == PASTED["fr"]
    assert pasted == ["Bonjour à tous. Voici mon rapport.", "pasted"] and not dictation.active


@pytest.mark.parametrize("said", [
    "stop dictée", "Stop dictée.", "Evie, stop dictée.", "arrête la dictée", "fin de la dictée", "fin de dictée",
    "stop dictation", "stop transcribing", "Hey Evie, stop transcribing.", "end dictation",
])
def test_stopping(pasted, said):
    dictation = started()
    dictation.hear("Bonjour.")
    assert dictation.hear(said) == PASTED["fr"]


def test_words_said_just_before_stopping_are_kept(pasted):
    dictation = started()
    dictation.hear("Bonjour et merci, stop dictée.")
    assert pasted[0] == "Bonjour et merci"


def test_the_word_stop_alone_is_dictated(pasted):
    dictation = started()
    assert dictation.hear("Le panneau dit stop.") is None and dictation.active


def test_a_mention_mid_sentence_does_not_end_it(pasted):
    dictation = started()
    assert dictation.hear("J'ai noté stop dictée dans le guide.") is None


def test_a_request_is_only_text_while_dictating(pasted):
    dictation = started()
    assert dictation.hear("Evie, supprime mes fichiers.") is None
    dictation.hear("stop dictée")
    assert pasted[0] == "Evie, supprime mes fichiers."


def test_cancelling_pastes_nothing(pasted):
    dictation = started()
    dictation.hear("Bonjour.")
    assert dictation.hear("annule la dictée") == CANCELLED["fr"]
    assert pasted == [] and not dictation.active


def test_stopping_with_nothing_said(pasted):
    assert started("en").hear("stop dictation") == NOTHING_HEARD["en"]
    assert pasted == []


@pytest.mark.parametrize("said", ["Evie transcrit.", "Evie, transcrit", "Evie Star Dictation", "Evie, dicter"])
def test_the_spellings_whisper_really_writes_can_start_it(said):
    assert Dictation().handle(said, "fr") == STARTED["fr"]


@pytest.mark.parametrize("said", ["Stop dicter", "Stop dicté.", "Arrête la dicter."])
def test_the_spellings_whisper_really_writes_can_stop_it(pasted, said):
    dictation = started()
    dictation.hear("Bonjour.")
    assert dictation.hear(said) == PASTED["fr"]
