from datetime import datetime

import pytest

from orion.timers import HOW_LONG, NOTHING_RUNNING, WHEN, Timers, parse_clock, parse_duration, say_duration

NOW = datetime(2026, 11, 1, 10, 0)


@pytest.fixture
def timers(tmp_path):
    return Timers(tmp_path / "timers.json")


@pytest.mark.parametrize("said, seconds", [
    ("5 minutes", 300), ("cinq minutes", 300), ("une minute", 60), ("a minute", 60), ("one minute", 60),
    ("an hour", 3600), ("une heure", 3600), ("1h30", 5400), ("2 h 15", 8100), ("une heure trente", 5400),
    ("une heure et demie", 5400), ("an hour and a half", 5400), ("une demi-heure", 1800),
    ("half an hour", 1800), ("un quart d'heure", 900), ("trois quarts d'heure", 2700),
    ("a quarter of an hour", 900), ("90 secondes", 90), ("30 seconds", 30), ("vingt-cinq minutes", 1500),
    ("twenty five minutes", 1500), ("2 minutes 30", 150), ("5 minutes et demie", 330),
    ("1 heure 30 minutes", 5400), ("rien du tout", None),
])
def test_durations_in_both_languages(said, seconds):
    assert parse_duration(said) == seconds


@pytest.mark.parametrize("said, hour, minute, day", [
    ("à 15h", 15, 0, 1), ("à 15 h 30", 15, 30, 1), ("at 3 pm", 15, 0, 1), ("at 3:30", 15, 30, 1),
    ("at 9 am", 9, 0, 2), ("à 8 heures", 20, 0, 1), ("à 8 heures du matin", 8, 0, 2),
    ("à 3 heures de l'après-midi", 15, 0, 1), ("à midi", 12, 0, 1), ("at midnight", 0, 0, 2),
    ("à trois heures", 15, 0, 1), ("at noon", 12, 0, 1),
])
def test_clock_times_give_the_next_one_that_comes(said, hour, minute, day):
    assert parse_clock(said, NOW) == datetime(2026, 11, day, hour, minute)


@pytest.mark.parametrize("seconds, language, spoken", [
    (300, "en", "5 minutes"), (60, "fr", "1 minute"), (5400, "en", "1 hour 30 minutes"),
    (45, "fr", "45 secondes"), (150, "fr", "2 minutes 30 secondes"), (3700, "fr", "1 heure 1 minute"),
])
def test_durations_are_said_properly(seconds, language, spoken):
    assert say_duration(seconds, language) == spoken


@pytest.mark.parametrize("said", [
    "mets un minuteur de 5 minutes", "Evie, mets un minuteur de 5 minutes.", "minuteur de cinq minutes",
    "lance un timer de 5 minutes", "set a timer for 5 minutes", "set a 5 minute timer", "5 minute timer",
    "Hey Evie, can you start a timer for five minutes?", "peux-tu mettre un minuteur de 5 minutes",
])
def test_she_starts_a_timer(timers, said):
    assert timers.handle(said, "en", NOW)
    assert [timer.seconds for timer in timers.running] == [300]
    assert timers.running[0].label is None


def test_she_says_the_time_she_really_set(timers):
    assert timers.handle("minuteur de 5 minutes", "fr", NOW) == "Minuteur de 5 minutes lancé."
    assert timers.handle("set a timer for 90 seconds", "en", NOW) == "Timer set for 1 minute 30 seconds."


def test_a_timer_with_no_length_gets_a_question(timers):
    assert timers.handle("mets un minuteur", "fr", NOW) == HOW_LONG["fr"]
    assert timers.running == []


@pytest.mark.parametrize("said", [
    "c'est quoi un minuteur en Python", "what is a timer", "explain how a timer works",
    "how does a 5 minute timer work", "comment marche un timer", "quelle heure est-il", "ouvre Discord",
])
def test_talking_about_timers_is_not_a_command(timers, said):
    assert timers.handle(said, "en", NOW) is None and timers.running == []


@pytest.mark.parametrize("said, seconds, label", [
    ("rappelle-moi dans 20 minutes d'appeler maman", 1200, "appeler maman"),
    ("Evie, rappelle-moi d'appeler maman dans 20 minutes.", 1200, "appeler maman"),
    ("dans 20 minutes, rappelle-moi d'appeler maman", 1200, "appeler maman"),
    ("remind me in 20 minutes to call Mum", 1200, "call Mum"),
    ("remind me to call Mum in 20 minutes", 1200, "call Mum"),
    ("in 20 minutes remind me to call Mum", 1200, "call Mum"),
    ("remind me in half an hour to take out the bins", 1800, "take out the bins"),
    ("rappelle-moi dans une heure et demie de sortir le linge", 5400, "sortir le linge"),
    ("rappelle-moi à 15h d'appeler maman", 18000, "appeler maman"),
    ("remind me at 3 pm to call Mum", 18000, "call Mum"),
    ("remind me to call Mum at 3 pm", 18000, "call Mum"),
    ("préviens-moi dans 10 minutes", 600, None),
])
def test_she_sets_a_reminder(timers, said, seconds, label):
    assert timers.handle(said, "fr", NOW)
    assert timers.running[0].seconds == seconds and timers.running[0].label == label


def test_a_clock_reminder_says_when_it_will_ring(timers):
    assert timers.handle("remind me at 3 pm to call Mum", "en", NOW) == "OK, I'll remind you at 3:00 PM."
    assert timers.handle("rappelle-moi à 15 h 30 de partir", "fr", NOW) == "Ok, je te le rappelle à 15 h 30."
    assert timers.handle("remind me at 9 am to leave", "en", NOW) == "OK, I'll remind you tomorrow at 9:00 AM."


def test_a_reminder_with_no_time_gets_a_question(timers):
    assert timers.handle("rappelle-moi d'appeler maman", "fr", NOW) == WHEN["fr"]
    assert timers.running == []


@pytest.mark.parametrize("said", ["rappelle-moi ce qu'on a dit hier", "remind me what the capital of Peru is"])
def test_a_question_for_her_is_not_a_reminder(timers, said):
    assert timers.handle(said, "fr", NOW) is None


def test_memory_commands_are_not_reminders(timers):
    assert timers.handle("rappelle-toi que mon examen est lundi", "fr", NOW) is None


def test_how_long_is_left(timers):
    timers.handle("minuteur de 5 minutes", "fr", NOW)
    assert timers.handle("il reste combien de temps", "fr", NOW) == "Minuteur de 5 minutes : il reste 5 minutes."


def test_several_timers_mention_the_others(timers):
    timers.handle("minuteur de 5 minutes", "en", NOW)
    timers.handle("remind me in 1 minute to call Mum", "en", NOW)
    timers.handle("set a timer for 10 minutes", "en", NOW)
    assert timers.handle("how long is left?", "en", NOW) == "Call Mum: 1 minute left. Plus 2 more after that."


def test_asking_with_nothing_running(timers):
    assert timers.handle("combien de temps reste sur le minuteur", "fr", NOW) == NOTHING_RUNNING["fr"]
    assert timers.handle("how much time is left in the game", "en", NOW) is None


@pytest.mark.parametrize("said", ["annule le minuteur", "cancel the timer", "arrête le timer", "stop my reminder"])
def test_cancelling_stops_the_soonest(timers, said):
    timers.handle("minuteur de 5 minutes", "fr", NOW)
    timers.handle("minuteur de 10 minutes", "fr", NOW)
    assert timers.handle(said, "fr", NOW)
    assert [timer.seconds for timer in timers.running] == [600]


@pytest.mark.parametrize("said", ["annule tous les minuteurs", "cancel all timers", "annule mes rappels"])
def test_cancelling_all_of_them(timers, said):
    timers.handle("minuteur de 5 minutes", "fr", NOW)
    timers.handle("minuteur de 10 minutes", "fr", NOW)
    assert timers.handle(said, "fr", NOW) and timers.running == []


def test_cancelling_nothing_says_so(timers):
    assert timers.handle("annule le minuteur", "fr", NOW) == NOTHING_RUNNING["fr"]


def test_it_rings_once_when_time_is_up(timers):
    timers.handle("minuteur de 5 minutes", "fr", NOW)
    start = NOW.timestamp()
    assert timers.ring(start + 299) == []
    assert timers.ring(start + 300) == [("C'est l'heure ! Ton minuteur de 5 minutes est fini.", "fr")]
    assert timers.ring(start + 301) == []


def test_a_reminder_rings_with_his_own_words_in_his_language(timers):
    timers.handle("remind me in 1 minute to call Mum", "en", NOW)
    assert timers.ring(NOW.timestamp() + 60) == [("Reminder: call Mum.", "en")]


def test_a_reminder_survives_a_restart(timers):
    timers.handle("remind me in 1 hour to call Mum", "en", NOW)
    assert Timers(timers.path).ring(NOW.timestamp() + 3600) == [("Reminder: call Mum.", "en")]


def test_one_that_finished_while_she_was_off_still_rings(timers):
    timers.handle("remind me in 1 minute to call Mum", "en", NOW)
    assert Timers(timers.path).ring(NOW.timestamp() + 99999)


def test_a_damaged_file_loses_nothing_else(tmp_path):
    path = tmp_path / "timers.json"
    path.write_text("not json", encoding="utf-8")
    assert Timers(path).running == []
