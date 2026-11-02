"""Terminal chat.

python -m orion            type, read the replies
python -m orion --speak    type, hear the replies
python -m orion --voice    hold a key to talk, hear the replies
python -m orion --listen   hands-free: say her name, hear the replies
python -m orion --calibrate   teach her how she hears her name in your voice
python -m orion "a question"
"""

import os
import sys
import time

import ollama
import yaml

from .agent import Agent
from .config import Config, build_system_prompt, language_notes, load_config
from .confirm import VoiceConfirmer, confirm_by_keyboard
from .controls import Controls
from .file_index import FileIndex
from .game import GAME_EXIT_CODE, GameWatch
from .language import guess_language
from .llm import create_llm
from .memory import Memory
from .music import Music
from .tools import build_registry
from .web import Browser

MIN_SPEECH_SECONDS = 0.3
WAKE_REPLIES = {"en": "Yes?", "fr": "Oui ?"}
CALIBRATION_ROUNDS = 8
CALIBRATION_WAIT_SECONDS = 8


def build_agent() -> tuple[Agent, str]:
    config = load_config()
    memory = Memory(config.memory) if config.memory.enabled else None
    tools = build_registry(config)
    tools.confirm = confirm_by_keyboard
    agent = Agent(
        create_llm(config.llm),
        tools,
        build_system_prompt(config, memory),
        config.llm.max_tool_rounds,
        config.llm.context_tokens,
        memory,
        language_notes(config),
        lambda: build_system_prompt(config, memory),
        Browser(config.system.websites, config.web),
        controls=Controls(tools.approve, config.system.app_aliases, config.system.confirm_before_closing),
        main_language=config.assistant.main_language,
        music=Music(config.music),
    )
    return agent, config.assistant.name


def build_speaker(config: Config, ui=None):
    # Imported here so that plain text chat starts fast and needs no audio setup.
    from .tts import KokoroEngine, Player, Speaker

    print("Loading the voice...", flush=True)
    # With no captions, stopping early would lose the rest of the reply, so she says it all.
    limit = config.tts.max_spoken_chars if config.ui.captions else sys.maxsize
    return Speaker(KokoroEngine(config.tts), Player(config.voice.output_device, ui), limit)


def show_tool(name: str, arguments: dict) -> None:
    print(f"[{name} {arguments}]", flush=True)


def speak(name: str, text: str, language: str, speaker, ui) -> None:
    """A fixed line from Python, with no model involved."""
    print(f"{name}: {text}\n", flush=True)
    ui.reply(text)
    speaker.begin(language)
    speaker.feed(text)
    speaker.finish()


def ask(agent: Agent, name: str, question: str, speaker=None, language: str = "en", ui=None) -> None:
    if speaker:
        speaker.begin(language)
    if ui:
        ui.heard(question)
        ui.state("thinking")

    def on_text(text: str) -> None:
        print(text, end="", flush=True)
        if ui:
            ui.reply(text)
        if speaker:
            speaker.feed(text)

    print(f"{name}: ", end="", flush=True)
    try:
        agent.ask(question, on_text, show_tool)
    except (ConnectionError, ollama.ResponseError) as e:
        print(f"\nCould not reach the model: {e}\nIs Ollama running?", end="")
    print("\n", flush=True)
    if speaker:
        speaker.finish()
    if ui:
        ui.level(0)
        ui.state("idle")


def run_voice(agent: Agent, name: str) -> None:
    from .mic import SAMPLE_RATE, Recorder
    from .stt import Transcriber
    from .timers import Timers
    from .ui import Interface
    from .voice import PushToTalk

    config = load_config()
    ui = Interface(config.ui)
    try:
        ui.start()
    except OSError:
        print(f"{name} is already running.")
        return
    ui.state("thinking")
    print("Loading the speech model...", flush=True)
    transcriber = Transcriber(config.stt, name)
    speaker = build_speaker(config, ui)
    talk = PushToTalk(
        config.voice.push_to_talk_key, Recorder(config.voice.input_device), speaker.stop
    )
    key = config.voice.push_to_talk_key.upper()

    def listen_for_answer(timeout: float):
        """Lets Jean answer "yes" or "no" with the same hold-to-talk key."""
        ui.state("listening")
        deadline = time.monotonic() + timeout
        talk.paused = False
        try:
            while time.monotonic() < deadline or talk.recording:
                result = talk.next_result(timeout=0.2)
                if result is not None and not isinstance(result, Exception):
                    return result
            return None
        finally:
            talk.paused = True
            ui.state("thinking")

    timers = Timers()
    agent.screen = ui
    agent.timers = timers
    agent.tools.confirm = VoiceConfirmer(
        speaker, transcriber, listen_for_answer, ui.needs_ok if config.ui.approval_box else None
    )
    ui.state("idle")
    print(
        f"{name} is listening. Hold {key} to talk, press it while she answers to stop her, "
        "and press Ctrl+C to quit.\n",
        flush=True,
    )

    with talk.listen():
        try:
            while True:
                # The timeout lets Ctrl+C get through on Windows.
                result = talk.next_result(timeout=0.2)
                ui.state("listening" if talk.recording else "idle")
                if not talk.recording:
                    for text, language in timers.ring():
                        talk.paused = True
                        speak(name, text, language, speaker, ui)
                        talk.paused = False
                if result is None:
                    continue
                if isinstance(result, Exception):
                    print(f"Microphone error: {result}\n")
                    continue
                if len(result) < SAMPLE_RATE * MIN_SPEECH_SECONDS:
                    print(f"Too short. Hold {key} while you speak.\n")
                    continue
                talk.paused = True
                try:
                    transcript = transcriber.transcribe(result)
                    if transcript.text:
                        print(f"You ({transcript.language}, {transcript.seconds:.1f}s): {transcript.text}")
                        language = guess_language(transcript.text, agent.main_language)
                        ask(agent, name, transcript.text, speaker, language, ui)
                    else:
                        print("I didn't catch any speech.\n")
                finally:
                    talk.paused = False
        except KeyboardInterrupt:
            speaker.stop()
        finally:
            ui.stop()


def run_listen(agent: Agent, name: str, after_game: bool = False) -> None:
    from .ui import Interface

    if GameWatch().running():
        sys.exit(GAME_EXIT_CODE)
    config = load_config()
    # He just left a game: back in the background, not full screen over his desktop.
    config.ui.open_window = config.ui.open_window and not after_game
    ui = Interface(config.ui)
    try:
        ui.start()
    except OSError:
        print(f"{name} is already running.")
        return
    try:
        listen(agent, name, config, ui)
    finally:
        # Also after a crash: Evie.bat restarts her, and she'd open a second window.
        ui.stop()


def listen(agent: Agent, name: str, config: Config, ui) -> None:
    from pynput import keyboard

    from .dictation import Dictation
    from .media import MusicHold
    from .mic import SAMPLE_RATE, MicStream
    from .stop_word import StopListener
    from .stt import Transcriber
    from .timers import Timers
    from .ui import audio_level
    from .vad import SpeechProbability, UtteranceDetector
    from .voice import parse_key
    from .wake import Attention, read_heard_names
    from .window import is_locked

    ui.state("thinking")
    print("Loading the speech model...", flush=True)
    transcriber = Transcriber(config.stt, name)
    speaker = build_speaker(config, ui)
    speech_probability = SpeechProbability()
    detector = UtteranceDetector(config.voice.end_silence_seconds)
    attention = Attention(
        config.assistant.wake_words,
        config.voice.follow_up_seconds,
        config.assistant.near_names + read_heard_names(),
    )
    mic = MicStream(config.voice.input_device)
    held = MusicHold(config.music.pause_while_talking, config.music.resume_after_seconds)

    stop_key = parse_key(config.voice.push_to_talk_key)

    def on_press(key) -> None:
        if key == stop_key and mic.muted:
            speaker.stop()

    def listen_for_answer(timeout: float):
        """Opens the mic for one reply, then closes it again."""
        ui.state("listening")
        mic.clear()
        speech_probability.reset()
        detector.reset()
        deadline = time.monotonic() + timeout
        mic.muted = False
        try:
            while time.monotonic() < deadline or detector.speaking:
                frame = mic.next_frame(timeout=0.2)
                if frame is None:
                    continue
                utterance = detector.push(frame, speech_probability(frame))
                if utterance is not None:
                    return utterance
            return None
        finally:
            mic.muted = True
            ui.state("thinking")

    def say_with_mic_off(*lines: tuple[str, str]) -> None:
        mic.muted = True
        ui.state("thinking")  # her voice takes a moment, and the corner sphere leaves when she's idle
        ui.called()
        held.hold()
        with StopListener(mic, transcriber, speaker.stop):
            for text, language in lines:
                speak(name, text, language, speaker, ui)
        mic.clear()
        speech_probability.reset()
        detector.reset()
        attention.answered(time.monotonic())
        held.finished(time.monotonic())
        mic.muted = False

    def close_for_game(game: str) -> None:
        print(f"{game} is running, so {name} is closing until it ends.", flush=True)
        held.let_go()
        free_gpu = getattr(agent.llm, "game_started", None)
        if free_gpu:
            free_gpu()
        ui.stop()
        # Not sys.exit: the audio and GPU libraries can crash on the way out, and
        # Evie.bat has to get this exact code or it would restart her during the game.
        os._exit(GAME_EXIT_CODE)

    timers = Timers()
    dictation = Dictation()
    games = GameWatch()
    agent.screen = ui
    agent.timers = timers
    agent.dictation = dictation
    agent.on_music_started = held.hold
    agent.controls.held = held
    agent.tools.confirm = VoiceConfirmer(
        speaker, transcriber, listen_for_answer, ui.needs_ok if config.ui.approval_box else None
    )
    ui.state("idle")

    print(
        f'{name} is listening. Say "{name}, ..." to talk to her, press '
        f"{config.voice.push_to_talk_key.upper()} to stop her mid-answer, and Ctrl+C to quit.\n",
        flush=True,
    )

    with mic, keyboard.Listener(on_press=on_press):
        try:
            while True:
                # The timeout lets Ctrl+C get through on Windows.
                frame = mic.next_frame(timeout=0.2)
                mic.keep_alive()
                if not detector.speaking:
                    game = None if dictation.active else games.game_started()
                    if game:
                        close_for_game(game)
                    held.tick(time.monotonic(), dictation.active)
                    alerts = timers.ring()
                    if alerts:
                        say_with_mic_off(*alerts)
                        continue
                if frame is None:
                    continue
                utterance = detector.push(frame, speech_probability(frame))
                # The orb stays in listening mode for as long as she's awake.
                awake = dictation.active or detector.speaking or attention.awake(time.monotonic())
                ui.state("listening" if awake else "idle")
                if detector.speaking:
                    ui.level(audio_level(frame))
                if utterance is None:
                    continue
                # A locked PC means he's away, and nothing she does here asks first any more.
                if is_locked() and not config.voice.listen_when_locked:
                    continue
                ui.state("thinking")
                transcript = transcriber.transcribe(utterance)
                seconds = len(utterance) / SAMPLE_RATE
                if dictation.active:
                    # Never reaches the agent: dictated words are text, not requests.
                    reply = dictation.hear(transcript.text) if transcript.text else None
                    if reply:
                        say_with_mic_off((reply, dictation.language))
                    continue
                # Speech that isn't for her is dropped here: never shown, never stored.
                if not transcript.text or not attention.hears(transcript.text, time.monotonic(), seconds):
                    continue
                ui.called()
                held.hold()
                # The mic is off while she answers, so she can't hear herself.
                mic.muted = True
                print(f"You ({transcript.language}, {transcript.seconds:.1f}s): {transcript.text}")
                language = guess_language(transcript.text, agent.main_language)
                just_her_name = attention.called(transcript.text, seconds)
                if just_her_name:
                    # Just her name: answer at once, with no model, and wait for the rest.
                    ui.heard(transcript.text)
                    speaker.begin(language)
                    speaker.feed(WAKE_REPLIES[language])
                    speaker.finish()
                else:
                    with StopListener(mic, transcriber, speaker.stop):
                        ask(agent, name, transcript.text, speaker, language, ui)
                mic.clear()
                speech_probability.reset()
                detector.reset()
                attention.answered(time.monotonic())
                # After just her name, the rest of the sentence is still to come.
                held.finished(time.monotonic(), config.voice.follow_up_seconds if just_her_name else None)
                mic.muted = False
        except KeyboardInterrupt:
            speaker.stop()


def run_calibrate(name: str) -> None:
    """Learns how Whisper writes her name in Jean's own voice. Audio is never kept."""
    from .mic import MicStream
    from .stt import Transcriber
    from .vad import SpeechProbability, UtteranceDetector
    from .wake import read_heard_names, save_heard_names, spoken_name

    config = load_config()
    print("Loading the speech model...", flush=True)
    transcriber = Transcriber(config.stt, name)
    speech_probability = SpeechProbability()
    detector = UtteranceDetector(config.voice.end_silence_seconds)
    known = {*config.assistant.wake_words, *config.assistant.near_names, *read_heard_names()}
    heard: list[str] = []
    print(f"Say \"{name}\" each time you are asked, the way you normally would.\n", flush=True)

    with MicStream(config.voice.input_device) as mic:
        for number in range(1, CALIBRATION_ROUNDS + 1):
            print(f"{number}/{CALIBRATION_ROUNDS}: say \"{name}\" now", flush=True)
            mic.clear()
            speech_probability.reset()
            detector.reset()
            deadline = time.monotonic() + CALIBRATION_WAIT_SECONDS
            while time.monotonic() < deadline or detector.speaking:
                frame = mic.next_frame(timeout=0.2)
                if frame is None:
                    continue
                utterance = detector.push(frame, speech_probability(frame))
                if utterance is not None:
                    text = transcriber.transcribe(utterance).text
                    spelling = spoken_name(text)
                    print(f"   heard: {text!r}", flush=True)
                    if spelling:
                        heard.append(spelling)
                    break

    new = sorted(set(heard) - known)
    correct = sum(spelling in known for spelling in heard)
    print(f"\nRecognized {correct} of {CALIBRATION_ROUNDS} straight away.")
    if new:
        save_heard_names(new)
        print(f"Added these to heard_names.txt: {', '.join(new)}")
    print("Delete a line in heard_names.txt if she starts waking up by mistake.")


def show_memory(agent: Agent) -> None:
    if not agent.memory:
        print("Memory is turned off in config.yaml.\n")
        return
    facts = agent.memory.facts()
    print("Facts she remembers:")
    print("\n".join(f"  {number}. {text}" for number, text in facts) or "  (none)")
    print(f"Recent messages in mind: {len(agent.memory.recent())}\n")


def wipe_memory(agent: Agent, name: str) -> tuple[Agent, str]:
    if not agent.memory:
        print("Memory is turned off in config.yaml.\n")
        return agent, name
    if input('This erases every fact and past conversation. Type "yes" to confirm: ').strip().lower() != "yes":
        print("Nothing erased.\n")
        return agent, name
    agent.memory.wipe()
    print("Her memory is erased.\n")
    return build_agent()


def chat(agent: Agent, name: str, speaker=None) -> None:
    print(f"{name} is ready. Commands: /reset, /reload, /memory, /wipe, /exit\n")
    while True:
        try:
            question = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if question == "/exit":
            break
        if question == "/reset":
            # Rebuilt, so that what she learned in this chat is in her prompt.
            agent, name = build_agent()
            print("Conversation cleared. Her memory is kept.\n")
        elif question == "/memory":
            show_memory(agent)
        elif question == "/wipe":
            agent, name = wipe_memory(agent, name)
        elif question == "/reload":
            try:
                agent, name = build_agent()
                if speaker:
                    speaker = build_speaker(load_config())
                print("Config and persona reloaded. Conversation cleared.\n")
            except (OSError, ValueError, yaml.YAMLError) as e:
                print(f"Could not reload, keeping the current settings:\n{e}\n")
        elif question and speaker:
            ask(agent, name, question, speaker, guess_language(question, agent.main_language))
        elif question:
            ask(agent, name, question)


def main() -> None:
    # Keeps French accents intact in the Windows console.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stdin.reconfigure(encoding="utf-8")
    agent, name = build_agent()
    arguments = sys.argv[1:]
    FileIndex(load_config().files).keep_fresh()

    if arguments == ["--calibrate"]:
        run_calibrate(name)
    elif arguments == ["--listen", "--after-game"]:
        run_listen(agent, name, after_game=True)
    elif arguments == ["--listen"]:
        run_listen(agent, name)
    elif arguments == ["--voice"]:
        run_voice(agent, name)
    elif arguments == ["--speak"]:
        chat(agent, name, build_speaker(load_config()))
    elif arguments:
        ask(agent, name, " ".join(arguments))
    else:
        chat(agent, name)


if __name__ == "__main__":
    main()
