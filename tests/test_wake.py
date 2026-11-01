import numpy as np
import pytest

from orion.mic import FRAME_SAMPLES
from orion.vad import FRAME_SECONDS, SpeechProbability, UtteranceDetector
from orion.wake import (
    Attention, is_addressed, is_name_only, read_heard_names, save_heard_names, spoken_name,
)

NAMES = ["evie"]


@pytest.mark.parametrize("text", [
    "Evie, what time is it?",
    "Évie, lis le PDF.",
    "Hey Evie, open my notes.",
    "Salut Evie, ça va ?",
    "Dis Evie, tu peux m'aider ?",
    "OK Evie.",
    "Evie?",
    "Tu peux m'aider, Evie ?",
    "Can you help me with this, Evie?",
    "Can you help me with this Evie?",
])
def test_speech_meant_for_her(text):
    assert is_addressed(text, NAMES)


@pytest.mark.parametrize("text", [
    "Every day I go to class.",
    "I was talking to Evie yesterday.",
    "I was talking to Evie.",
    "J'ai parlé avec Evie.",
    "My friend Evie is coming over.",
    "Évidemment, je suis d'accord.",
    "Hey, can you pass me the salt?",
    "",
])
def test_speech_not_meant_for_her(text):
    assert not is_addressed(text, NAMES)


@pytest.mark.parametrize("text", ["Evie", "Evie.", "Evie ?", "Évie !", "Hey Evie", "OK Evie.", "Dis Evie", "Eh, Evie !"])
def test_just_her_name_wakes_her(text):
    assert is_name_only(text, NAMES)


@pytest.mark.parametrize("text", [
    "Evie, ouvre Chrome", "Salut Evie", "Bonjour Evie", "Tu peux m'aider, Evie ?", "Every", "hey", "",
])
def test_more_than_her_name_is_a_real_request(text):
    assert not is_name_only(text, NAMES)


def test_she_stays_awake_after_answering():
    attention = Attention(NAMES, follow_up_seconds=10)
    assert not attention.awake(100)
    attention.answered(100)
    assert attention.awake(109) and not attention.awake(111)


NEAR = ["avi", "levy"]


def test_near_names_wake_her_on_a_short_word():
    attention = Attention(NAMES, 10, NEAR)
    assert attention.hears("Levy", now=0, seconds=1.2) and attention.called("Hey Avi", seconds=1.5)


def test_near_names_never_count_in_a_longer_clip():
    attention = Attention(NAMES, 10, NEAR)
    assert not attention.hears("Levy", now=0, seconds=3) and not attention.called("Levy", seconds=3)


def test_near_names_never_count_inside_a_sentence():
    attention = Attention(NAMES, 10, NEAR)
    assert attention.called("Levy said no", seconds=1.5) is False


def test_her_real_name_still_works_in_a_long_clip():
    attention = Attention(NAMES, 10, NEAR)
    assert attention.hears("Evie, ouvre Chrome et lance la musique", now=0, seconds=5)
    assert attention.called("Evie", seconds=5)


@pytest.mark.parametrize("text, spelling", [("Evie.", "evie"), ("Hey Avi!", "avi"), ("Levy", "levy"), ("", None), ("one two three", None)])
def test_calibration_keeps_the_spoken_name(text, spelling):
    assert spoken_name(text) == spelling


def test_calibration_results_add_up(tmp_path, monkeypatch):
    monkeypatch.setattr("orion.wake.HEARD_NAMES_FILE", tmp_path / "heard.txt")
    assert read_heard_names() == []
    save_heard_names(["levy", "avi"])
    save_heard_names(["avi", "evee"])
    assert read_heard_names() == ["avi", "evee", "levy"]


def test_extra_spellings_can_be_added_in_the_config():
    assert is_addressed("Eevee, tu es là ?", ["evie", "eevee"])


def test_follow_up_needs_no_name_until_the_window_ends():
    attention = Attention(NAMES, follow_up_seconds=10)
    assert not attention.hears("and the next one?", now=100)
    attention.answered(now=100)
    assert attention.hears("and the next one?", now=105)
    assert not attention.hears("and the next one?", now=111)
    assert attention.hears("Evie, and the next one?", now=111)


def frames(count, value=0.1):
    return [np.full(FRAME_SAMPLES, value, dtype=np.float32) for _ in range(count)]


def run(detector, scores):
    return [
        result for result in (detector.push(frame, score) for frame, score in zip(frames(len(scores)), scores))
        if result is not None
    ]


def seconds(value):
    return round(value / FRAME_SECONDS)


def test_a_sentence_ends_after_the_silence():
    detector = UtteranceDetector(end_silence_seconds=0.8)
    results = run(detector, [0.9] * seconds(1) + [0.0] * seconds(0.8))
    assert len(results) == 1


def test_a_short_pause_does_not_cut_the_sentence():
    detector = UtteranceDetector(end_silence_seconds=0.8)
    results = run(detector, [0.9] * seconds(1) + [0.0] * seconds(0.4) + [0.9] * seconds(1) + [0.0] * seconds(0.8))
    assert len(results) == 1
    assert len(results[0]) >= 2.4 * 16000


def test_the_start_of_the_word_is_kept():
    detector = UtteranceDetector(end_silence_seconds=0.8)
    silence = [0.0] * seconds(1)
    results = run(detector, silence + [0.9] * seconds(1) + [0.0] * seconds(0.8))
    spoken_and_tail = (seconds(1) + seconds(0.8)) * FRAME_SAMPLES
    assert len(results[0]) > spoken_and_tail + 0.25 * 16000


def test_a_cough_is_ignored():
    detector = UtteranceDetector(end_silence_seconds=0.8)
    assert run(detector, [0.9, 0.9, 0.0] * 3 + [0.0] * seconds(1)) == []
    assert run(detector, [0.9] * 4 + [0.0] * seconds(1)) == []


def test_endless_speech_is_cut_at_the_limit():
    detector = UtteranceDetector(end_silence_seconds=0.8)
    assert len(run(detector, [0.9] * seconds(31))) == 1


def test_silence_scores_low_and_tone_stays_quiet():
    probability = SpeechProbability()
    scores = [probability(np.zeros(FRAME_SAMPLES, dtype=np.float32)) for _ in range(30)]
    assert max(scores) < 0.2
