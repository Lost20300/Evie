from datetime import datetime

import pytest
from pydantic import BaseModel

from orion.agent import (
    GAME_REPLIES, GAVE_UP_MESSAGE, HIDDEN_REPLIES, NOTHING_DONE_REPLIES, REFUSED_REPLIES,
    SHOWN_REPLIES, SLEEP_REPLIES, Agent,
)
from orion.config import language_notes, load_config
from orion.llm import LLMReply, ToolCall
from orion.tools import Confirmation, Tool, ToolError, ToolRegistry
from orion.tools.system import GAME_NOTE, parse_open
from orion.web import parse_search


class EchoArgs(BaseModel):
    text: str


class FakeLLM:
    """Plays back scripted replies and records what it was offered."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.offered_tools = []

    def chat(self, messages, tools, on_text=None):
        self.offered_tools.append(bool(tools))
        self.last_messages = list(messages)
        return self.replies.pop(0)


def registry():
    return ToolRegistry([Tool("echo", "Echo", EchoArgs, lambda args: f"echo:{args.text}")])


def test_tool_result_goes_back_to_the_llm():
    llm = FakeLLM([LLMReply(tool_calls=[ToolCall("echo", {"text": "hi"})]), LLMReply(text="done")])
    agent = Agent(llm, registry(), "system")
    assert agent.ask("question") == "done"
    assert llm.last_messages[-1] == {"role": "tool", "tool_name": "echo", "content": "echo:hi"}
    assert llm.last_messages[-2]["tool_calls"][0]["function"]["name"] == "echo"


class OpenArgs(BaseModel):
    name: str


def app_registry(opened):
    def open_app(args):
        if args.name == "photoshop":
            raise ToolError("No app called photoshop.")
        opened.append(args.name)
        return f"Opened {args.name}."

    return ToolRegistry([Tool("open_app", "Open", OpenArgs, open_app)])


def test_opening_an_app_is_done_in_code_and_she_only_confirms():
    opened = []
    llm = FakeLLM([LLMReply(text="C'est ouvert.")])
    Agent(llm, app_registry(opened), "system").ask("ouvre la calculatrice")
    assert opened == ["calculatrice"]
    assert "[Opened calculatrice." in llm.last_messages[-1]["content"]
    assert llm.offered_tools == [False]


def test_an_unknown_app_goes_to_the_model():
    opened = []
    llm = FakeLLM([LLMReply(text="Je ne le trouve pas.")])
    Agent(llm, app_registry(opened), "system").ask("ouvre photoshop")
    assert opened == [] and llm.offered_tools == [True]
    assert "[Opened" not in llm.last_messages[-1]["content"]


class FakeScreen:
    def __init__(self):
        self.calls = []

    def hide(self):
        self.calls.append("hide")

    def show(self):
        self.calls.append("show")

    def sleep(self):
        self.calls.append("sleep")


# The first five are his own words, from when she told him she couldn't.
@pytest.mark.parametrize("said", [
    "Can you shut down Evie?",
    "Evie go to sleep, please.",
    "No, thank you, just shut down",
    "Don't lock the screen, you just go to sleep.",
    "No Evie you can leave I don't need you",
    "Okay, you can live now",
    "I don't need your help anymore. Thank you.",
    "Don't worry Evie, you can go to sleep",
    "Evie, go to sleep.",
    "Evie, good night.",
    "Evie, you can go.",
    "Evie, go away.",
    "Evie, turn off.",
    "Evie, va dormir.",
    "Evie, va te coucher.",
    "Evie, bonne nuit.",
    "Evie, tu peux partir.",
    "Evie, éteins-toi.",
    "Evie, ferme-toi.",
    "Evie, je n'ai pas besoin de toi.",
])
def test_she_goes_to_sleep_when_told(said):
    screen = FakeScreen()
    llm = FakeLLM([])
    reply = Agent(llm, registry(), "system", screen=screen).ask(said)
    assert screen.calls == ["sleep"] and reply in SLEEP_REPLIES.values() and llm.offered_tools == []


@pytest.mark.parametrize("said", [
    "Evie, shut down Chrome.",
    "Evie, shut down the computer.",
    "Evie, turn off the lights.",
    "Evie, how do I go to sleep faster?",
    "Evie, why can't I go to sleep?",
    "Evie, what time should I go to bed?",
    "Evie, comment aller dormir plus tôt ?",
    "Evie, what's a good night?",
    "Yesterday I was so tired after the exam that I really wanted to go to sleep",
])
def test_other_sentences_dont_send_her_to_sleep(said):
    screen = FakeScreen()
    Agent(FakeLLM([LLMReply(text="Sure.")]), registry(), "system", screen=screen).ask(said)
    assert "sleep" not in screen.calls


@pytest.mark.parametrize("said, name", [
    ("Ok, reopen Google Chrome", "Google Chrome"),
    ("Just open the application Discord", "Discord"),
    ("Just open Spotify", "Spotify"),
    ("Okay, can you open this chord?", "chord"),
    ("rouvre Chrome", "Chrome"),
    ("réouvre Chrome", "Chrome"),
])
def test_the_ways_he_really_opens_apps(said, name):
    assert parse_open(said).rstrip("?") == name


@pytest.mark.parametrize("said, wanted", [
    ("On Chrome, search up YouTube", "YouTube"),
    ("Evie, search up the weather in Paris", "the weather in Paris"),
    ("Ok, search for cats", "cats"),
    ("Sur Chrome, cherche des recettes", "des recettes"),
])
def test_the_ways_he_really_searches(said, wanted):
    assert parse_search(said) == wanted


def test_a_clear_reply_when_he_never_refused_anything():
    assert "didn't get a yes" in REFUSED_REPLIES["en"] and "pas eu de oui" in REFUSED_REPLIES["fr"]


def test_his_mishearings_of_discord_still_open_it():
    aliases = load_config().system.app_aliases
    assert all(aliases[said] == "Discord" for said in ("chord", "cord", "disc port"))


def test_she_answers_going_to_sleep_in_his_language():
    screen = FakeScreen()
    reply = Agent(FakeLLM([]), registry(), "system", screen=screen).ask("Evie, va dormir.")
    assert reply == SLEEP_REPLIES["fr"]


def test_going_to_sleep_needs_no_model():
    llm = FakeLLM([])
    Agent(llm, registry(), "system", screen=FakeScreen()).ask("Evie, go to sleep.")
    assert llm.offered_tools == []


class StreamingLLM(FakeLLM):
    def chat(self, messages, tools, on_text=None):
        reply = super().chat(messages, tools)
        for start in range(0, len(reply.text), 5):
            if on_text:
                on_text(reply.text[start:start + 5])
        return reply


RAW_CALL = "<tool_call>\n<function=open_app>\n<parameter=app_name>\nApple Music\n</parameter>\n</function>\n</tool_call>"


def test_a_raw_tool_call_never_reaches_his_ears():
    opened, heard = [], []
    agent = Agent(StreamingLLM([LLMReply(text=RAW_CALL)]), app_registry(opened), "system")
    assert agent.ask("open Apple Music", heard.append) == "Done."
    assert "".join(heard) == "Done." and opened == ["Apple Music"]
    assert "tool_call" not in agent.messages[-1]["content"]


def test_a_raw_tool_call_gets_a_french_reply_too():
    agent = Agent(StreamingLLM([LLMReply(text=RAW_CALL)]), app_registry([]), "system")
    assert agent.ask("ouvre Discord pour moi") == "C'est fait."


def test_a_normal_confirmation_still_streams():
    heard = []
    text = "Apple Music is open, enjoy your music."
    Agent(StreamingLLM([LLMReply(text=text)]), app_registry([]), "system").ask("open Apple Music", heard.append)
    assert "".join(heard) == text and len(heard) > 1


def test_a_short_confirmation_still_arrives():
    heard = []
    Agent(StreamingLLM([LLMReply(text="Opened.")]), app_registry([]), "system").ask("open Apple Music", heard.append)
    assert "".join(heard) == "Opened."


def test_the_way_she_mishears_apple_music_still_opens_it():
    aliases = load_config().system.app_aliases
    assert aliases["micromusic"] == aliases["micro music"] == "Apple Music"


def game_registry(opened):
    def open_app(args):
        name = args.name.lower()
        if name == "photoshop" or ((" et " in name or " and " in name) and "conquer" not in name):
            raise ToolError(f"No app called {args.name}.")
        opened.append(args.name)
        note = f" {GAME_NOTE}" if name == "apex" else ""
        return f"Opened {args.name}.{note}"

    return ToolRegistry([Tool("open_app", "Open", OpenArgs, open_app)])


class GameLLM(FakeLLM):
    def __init__(self, replies=()):
        super().__init__(replies)
        self.games = 0

    def game_started(self):
        self.games += 1


class StreamingLLM(FakeLLM):
    """Streams each reply in small pieces, like the real model."""

    def chat(self, messages, tools, on_text=None):
        reply = super().chat(messages, tools)
        if on_text:
            for start in range(0, len(reply.text), 8):
                on_text(reply.text[start:start + 8])
        return reply


@pytest.mark.parametrize("claim", [
    "C'est fait, le fichier est bien supprimé.", "Je t'ouvre Photoshop.", "Je vérifie ça pour toi.",
    "Done, I deleted it.", "J'ai supprimé le fichier.", "I'll check that for you.",
])
def test_a_claim_with_no_tool_is_never_shown(claim):
    llm = StreamingLLM([LLMReply(text=claim), LLMReply(text="Je ne peux pas faire ça.")])
    shown = []
    answer = Agent(llm, registry(), "system").ask("supprime le fichier", shown.append)
    assert answer == "Je ne peux pas faire ça." and "".join(shown) == answer


def test_a_second_claim_gets_a_fixed_honest_reply():
    llm = StreamingLLM([LLMReply(text="C'est fait."), LLMReply(text="C'est fait, promis.")])
    agent = Agent(llm, registry(), "system")
    shown = []
    agent.ask("supprime le fichier", shown.append)
    assert "".join(shown) == NOTHING_DONE_REPLIES["fr"]


def test_after_a_claim_she_can_really_act():
    llm = StreamingLLM([
        LLMReply(text="C'est fait."),
        LLMReply(tool_calls=[ToolCall("echo", {"text": "x"})]),
        LLMReply(text="Voilà le résultat."),
    ])
    shown = []
    assert Agent(llm, registry(), "system").ask("fais-le", shown.append) == "Voilà le résultat."
    assert "C'est fait" not in "".join(shown)


def test_text_before_a_tool_call_is_kept():
    llm = StreamingLLM([
        LLMReply(text="Je vérifie.", tool_calls=[ToolCall("echo", {"text": "x"})]),
        LLMReply(text="Fini."),
    ])
    shown = []
    Agent(llm, registry(), "system").ask("vérifie", shown.append)
    assert "".join(shown) == "Je vérifie.Fini."


def test_normal_replies_stream_in_full():
    text = "Une pile, c'est une structure où le dernier élément ajouté sort en premier."
    llm = StreamingLLM([LLMReply(text=text)])
    shown = []
    assert Agent(llm, registry(), "system").ask("c'est quoi une pile ?", shown.append) == text
    assert "".join(shown) == text and len(llm.offered_tools) == 1


def test_a_missing_app_is_stated_to_the_model():
    llm = FakeLLM([LLMReply(text="Je ne l'ai pas trouvé.")])
    Agent(llm, game_registry([]), "system").ask("ouvre photoshop")
    assert "No app called photoshop is installed" in llm.last_messages[-1]["content"]


def test_an_app_with_and_in_its_name_stays_whole():
    opened = []
    llm = FakeLLM([LLMReply(text="ok")])
    Agent(llm, game_registry(opened), "system").ask("open Command and Conquer")
    assert opened == ["Command and Conquer"]


def test_two_apps_in_one_sentence():
    opened = []
    llm = FakeLLM([LLMReply(text="ok")])
    Agent(llm, game_registry(opened), "system").ask("Evie, ouvre Discord et Steam")
    assert opened == ["Discord", "Steam"]


def test_starting_a_game_frees_the_gpu_and_skips_the_model():
    opened = []
    llm = GameLLM()
    shown = []
    answer = Agent(llm, game_registry(opened), "system").ask("ouvre Discord et lance Apex", shown.append)
    assert opened == ["Discord", "Apex"]
    assert llm.games == 1 and llm.offered_tools == []
    assert answer == GAME_REPLIES["fr"] and shown == [answer]


def test_a_game_with_a_missing_app_says_so():
    llm = GameLLM()
    answer = Agent(llm, game_registry([]), "system").ask("start photoshop and apex")
    assert "photoshop" in answer and GAME_REPLIES["en"] in answer


def test_she_steps_aside_when_she_opens_something():
    screen = FakeScreen()
    llm = FakeLLM([LLMReply(text="ok")])
    Agent(llm, game_registry([]), "system", screen=screen).ask("ouvre Discord")
    assert screen.calls == ["hide"]


def test_she_stays_when_the_app_is_not_found():
    screen = FakeScreen()
    llm = FakeLLM([LLMReply(text="Je ne le trouve pas.")])
    Agent(llm, game_registry([]), "system", screen=screen).ask("ouvre photoshop")
    assert screen.calls == []


def test_she_steps_aside_when_the_model_opens_an_app():
    screen = FakeScreen()
    llm = FakeLLM([
        LLMReply(tool_calls=[ToolCall("open_app", {"name": "Discord"})]), LLMReply(text="ok"),
    ])
    Agent(llm, game_registry([]), "system", screen=screen).ask("j'ai envie de parler à mes potes")
    assert screen.calls == ["hide"]


@pytest.mark.parametrize("text, call, reply", [
    ("Evie, cache-toi", "hide", HIDDEN_REPLIES["fr"]),
    ("montre le bureau", "hide", HIDDEN_REPLIES["fr"]),
    ("hide", "hide", HIDDEN_REPLIES["en"]),
    ("Evie, reviens", "show", SHOWN_REPLIES["fr"]),
    ("come back", "show", SHOWN_REPLIES["en"]),
])
def test_screen_commands_need_no_model(text, call, reply):
    screen = FakeScreen()
    llm = FakeLLM([])
    agent = Agent(llm, registry(), "system", screen=screen)
    agent.language = "fr" if reply in (HIDDEN_REPLIES["fr"], SHOWN_REPLIES["fr"]) else "en"
    assert agent.ask(text) == reply
    assert screen.calls == [call] and llm.offered_tools == []


def test_ordinary_sentences_do_not_move_her_window():
    screen = FakeScreen()
    llm = FakeLLM([LLMReply(text="ok")])
    Agent(llm, registry(), "system", screen=screen).ask("je reviens dans cinq minutes")
    assert screen.calls == []


def test_opening_needs_the_tool_to_be_enabled():
    llm = FakeLLM([LLMReply(text="ok")])
    Agent(llm, registry(), "system").ask("ouvre la calculatrice")
    assert llm.offered_tools == [True]


def guarded_registry():
    tool = Tool("risky", "Risky", EchoArgs, lambda args: "ran", lambda args: Confirmation(args.text))
    return ToolRegistry([tool], lambda action: False)


@pytest.mark.parametrize("question, language", [
    ("delete the file for me", "en"),
    ("supprime le fichier de mon bureau", "fr"),
])
def test_after_a_refusal_the_model_gets_no_chance_to_lie(question, language):
    llm = FakeLLM([
        LLMReply(tool_calls=[ToolCall("risky", {"text": "x"})]),
        LLMReply(text="Done, I deleted it!"),
    ])
    shown = []
    answer = Agent(llm, guarded_registry(), "system").ask(question, shown.append)
    assert answer == REFUSED_REPLIES[language]
    assert shown == [answer]
    assert len(llm.offered_tools) == 1


def test_she_remembers_the_refusal():
    llm = FakeLLM([LLMReply(tool_calls=[ToolCall("risky", {"text": "x"})]), LLMReply(text="ok")])
    agent = Agent(llm, guarded_registry(), "system")
    agent.ask("delete the file")
    agent.ask("what happened?")
    assert any(m["content"] == REFUSED_REPLIES["en"] for m in llm.last_messages)


def test_a_refusal_only_lasts_for_one_request():
    tools = registry()
    tools.refused = True
    Agent(FakeLLM([LLMReply(text="ok")]), tools, "system").ask("question")
    assert tools.refused is False


NOTES = {"en": "[Reply in English. Call the user Jean.]", "fr": "[Reply in French. Call the user Jean-Baptiste.]"}


def test_each_message_says_which_language_and_name_to_use():
    llm = FakeLLM([LLMReply(text="ok"), LLMReply(text="ok"), LLMReply(text="ok")])
    agent = Agent(llm, registry(), "system", language_notes=NOTES)
    agent.ask("what is the time?")
    assert NOTES["en"] in llm.last_messages[-1]["content"]
    agent.ask("je pense que tu as raison")
    assert NOTES["fr"] in llm.last_messages[-1]["content"]
    agent.ask("OK")  # could be either, so her main language wins
    assert NOTES["en"] in llm.last_messages[-1]["content"]


def test_language_notes_follow_the_config():
    config = load_config()
    assert language_notes(config)["fr"] == "[Reply in French. Call the user Jean-Baptiste.]"
    assert language_notes(config)["en"] == "[Reply in English. Call the user Jean.]"
    config.assistant.language = "fr"
    assert language_notes(config)["en"] == "[Reply in French. Call the user Jean-Baptiste.]"


def test_every_message_carries_the_real_time():
    llm = FakeLLM([LLMReply(text="ok")])
    Agent(llm, registry(), "system").ask("what time is it?")
    message = llm.last_messages[-1]["content"]
    assert message.startswith("[Current time: ") and message.endswith("what time is it?")
    assert str(datetime.now().year) in message


def test_answers_without_tools():
    agent = Agent(FakeLLM([LLMReply(text="51")]), registry(), "system")
    assert agent.ask("17 x 3?") == "51"


def test_runaway_loop_is_stopped():
    calls = [LLMReply(tool_calls=[ToolCall("echo", {"text": "x"})]) for _ in range(2)]
    llm = FakeLLM(calls + [LLMReply(text="best effort")])
    agent = Agent(llm, registry(), "system", max_tool_rounds=2)
    assert agent.ask("question") == "best effort"
    assert llm.offered_tools == [True, True, False]


def test_tool_markup_never_reaches_the_user():
    calls = [LLMReply(tool_calls=[ToolCall("echo", {"text": "x"})])]
    llm = FakeLLM(calls + [LLMReply(text="<tool_call>\n<function=echo>")])
    shown = []
    answer = Agent(llm, registry(), "system", max_tool_rounds=1).ask("question", shown.append)
    assert answer == GAVE_UP_MESSAGE
    assert shown == [GAVE_UP_MESSAGE]


def test_oldest_turns_are_forgotten_when_context_is_full():
    llm = FakeLLM([LLMReply(text="a" * 100), LLMReply(text="b" * 100), LLMReply(text="c")])
    agent = Agent(llm, registry(), "system", context_tokens=50)
    agent.ask("first")
    agent.ask("second")
    agent.ask("third")
    contents = [m["content"] for m in llm.last_messages]
    assert not any("first" in content for content in contents)
    assert "third" in contents[-1] and contents[0] == "system"


def test_reset_keeps_only_the_system_prompt():
    agent = Agent(FakeLLM([LLMReply(text="x")]), registry(), "system")
    agent.ask("question")
    agent.reset()
    assert agent.messages == [{"role": "system", "content": "system"}]


class FakeHandler:
    def __init__(self, reply):
        self.reply = reply
        self.active = False
        self.heard = []

    def handle(self, text, language):
        self.heard.append((text, language))
        return self.reply


def test_a_quick_action_never_reaches_the_model():
    llm = FakeLLM([])
    agent = Agent(llm, registry(), "system", controls=FakeHandler("Son coupé."))
    shown = []
    assert agent.ask("coupe le son", shown.append) == "Son coupé."
    assert "".join(shown) == "Son coupé." and llm.offered_tools == []


def test_timers_are_tried_only_where_they_can_ring():
    llm = FakeLLM([LLMReply("Rien.")])
    agent = Agent(llm, registry(), "system")
    assert agent.ask("mets un minuteur") == "Rien."


def test_a_timer_goes_in_the_conversation():
    agent = Agent(FakeLLM([]), registry(), "system")
    agent.timers = FakeHandler("Minuteur de 5 minutes lancé.")
    agent.ask("minuteur de 5 minutes")
    assert agent.messages[-1] == {"role": "assistant", "content": "Minuteur de 5 minutes lancé."}


def test_she_steps_aside_for_dictation():
    screen = FakeScreen()
    agent = Agent(FakeLLM([]), registry(), "system", screen=screen)
    agent.dictation = FakeHandler("Vas-y.")
    agent.dictation.active = True
    agent.ask("dictée")
    assert screen.calls == ["hide"]


def test_a_refused_close_gets_the_fixed_reply():
    llm = FakeLLM([])
    tools = registry()
    agent = Agent(llm, tools, "system", controls=FakeHandler(""))
    tools.refused = False

    def refuse(text, language):
        tools.refused = True
        return ""

    agent.controls.handle = refuse
    assert agent.ask("ferme Discord") == REFUSED_REPLIES["fr"] and llm.offered_tools == []


def test_clear_french_still_gets_french():
    llm = FakeLLM([LLMReply("Oui.")])
    Agent(llm, registry(), "system", language_notes=NOTES).ask("je pense que tu as raison")
    assert NOTES["fr"] in llm.last_messages[-1]["content"]


@pytest.mark.parametrize("unclear", ["Regina", "OK", "Discord ?", "42"])
def test_an_unclear_message_gets_english_even_in_a_french_chat(unclear):
    llm = FakeLLM([LLMReply("Oui."), LLMReply("Yes.")])
    agent = Agent(llm, registry(), "system", language_notes=NOTES)
    agent.ask("je pense que tu as raison")
    agent.ask(unclear)
    assert NOTES["en"] in llm.last_messages[-1]["content"]


def test_her_main_language_can_be_changed():
    llm = FakeLLM([LLMReply("Oui.")])
    Agent(llm, registry(), "system", language_notes=NOTES, main_language="fr").ask("Regina")
    assert NOTES["fr"] in llm.last_messages[-1]["content"]
