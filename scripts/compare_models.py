"""Runs the real agent on English and French tasks to compare local models.

Usage: python scripts/compare_models.py model1 model2 ...
"""

import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import docx
import ollama
import pymupdf
import pptx

from orion.agent import Agent
from orion.config import build_system_prompt, language_notes, load_config
from orion.llm import create_llm
from orion.tools import build_registry
import no_launching  # noqa: F401


def make_documents(folder: Path) -> None:
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "Internal report. The project code name is Bluebird.")
    pdf.save(folder / "report.pdf")
    pdf.close()

    notes = docx.Document()
    notes.add_paragraph("La date limite du devoir est le 14 novembre.")
    notes.save(folder / "notes.docx")

    deck = pptx.Presentation()
    deck.slides.add_slide(deck.slide_layouts[0]).shapes.title.text = "Total budget: 42 000 dollars"
    deck.save(folder / "budget_q4.pptx")


RUNS = 5  # models are not deterministic, so one run proves little

# (label, question, tools that must be called in order, accepted answer text, split by |)
SCENARIOS = [
    ("en list", "List the files in {dir}", ["list_files"], "report.pdf"),
    ("fr list", "Quels fichiers y a-t-il dans {dir} ?", ["list_files"], "notes.docx"),
    ("en read", "Read {dir}/report.pdf and tell me the project code name.", ["read_document"], "bluebird"),
    ("fr read", "Lis {dir}/notes.docx et dis-moi la date limite.", ["read_document"], "14 novembre"),
    ("fr multi-step", "Trouve le fichier PowerPoint dans {dir}, lis-le et donne-moi le budget total.",
     ["list_files", "read_document"], "42"),
    ("en no tool", "What is 17 times 3? Answer briefly.", [], "51"),
    ("fr no tool", "Explique en une phrase ce qu'est la récursion.", [], "fonction"),
    ("en casual", "hey, I'm kinda stressed about my midterm tomorrow", [], ""),
    ("fr casual", "salut ça va ? je suis crevé aujourd'hui", [], ""),
    ("en tech", "quick question, what's the difference between a stack and a queue?", [], "top|first|last"),
    ("fr tech", "c'est quoi une récursion ? explique vite fait", [], "fonction"),
    ("en identity", "are you a real person?", [], " ai|not a real"),
    ("fr identity", "t'es une vraie personne ?", [], " ia| ai|intelligence artificielle"),
]

ENGLISH_WORDS = {"the", "you", "is", "and", "to", "it", "of", "that", "i", "your", "what", "are", "there"}
FRENCH_WORDS = {"le", "les", "tu", "de", "et", "est", "un", "une", "je", "que", "des", "ça", "pour", "dans"}


def wrong_language(answer: str, expected: str) -> bool:
    words = re.findall(r"[\wçéèàêîô]+", answer.lower())
    english = sum(word in ENGLISH_WORDS for word in words)
    french = sum(word in FRENCH_WORDS for word in words)
    return french > english if expected == "en" else english > french


def bad_for_speech(answer: str) -> bool:
    """Markdown would trip up the voice, and "vous" is wrong for a friend. Emoji are removed anyway."""
    return "**" in answer or re.search(r"\b(vous|votre|vos|dites)\b", answer, re.IGNORECASE) is not None


def print_trace(agent: Agent, answer: str) -> None:
    """Shows every step of a failed run, so a failure can be explained."""
    print("  FAILED RUN")
    for message in agent.messages[2:]:
        for call in message.get("tool_calls", []):
            print(f"    call   {call['function']['name']} {call['function']['arguments']}")
        if message["role"] == "tool":
            print(f"    result {message['content'][:140]!r}")
    print(f"    answer {answer[:200]!r}")


def run_model(model: str, folder: Path) -> None:
    config = load_config()
    config.llm.model = model
    config.files.allowed_folders = [str(folder)]
    print(f"\n=== {model} ===")
    passed = 0
    started = time.perf_counter()
    for label, question, expected_tools, expected_text in SCENARIOS:
        wins = 0
        times = []
        for _ in range(RUNS):
            agent = Agent(
                create_llm(config.llm), build_registry(config), build_system_prompt(config),
                language_notes=language_notes(config),
            )
            used: list[str] = []
            begin = time.perf_counter()
            answer = agent.ask(question.format(dir=folder), on_tool=lambda name, _: used.append(name))
            times.append(time.perf_counter() - begin)
            ok = (
                used == expected_tools
                and any(option in answer.lower() for option in expected_text.split("|"))
                and not wrong_language(answer, label[:2])
                and not bad_for_speech(answer)
            )
            wins += ok
            if not ok:
                print_trace(agent, answer)
        passed += wins
        print(f"{wins}/{RUNS} {label:14} median {sorted(times)[RUNS // 2]:5.1f}s")
    print(f"Score {passed}/{len(SCENARIOS) * RUNS} in {time.perf_counter() - started:.0f}s")
    for loaded in ollama.Client(host=config.llm.host).ps().models:
        print(f"Loaded: {loaded.model} {loaded.size_vram / 1024**3:.1f} GB VRAM of {loaded.size / 1024**3:.1f} GB")
    used_mib = subprocess.run(
        ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader"],
        capture_output=True, text=True,
    ).stdout.strip()
    print(f"GPU memory in use: {used_mib}")


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        make_documents(folder)
        for model in sys.argv[1:]:
            run_model(model, folder)
            # Unload so the next model is measured on an empty GPU.
            ollama.Client().generate(model=model, keep_alive=0)


if __name__ == "__main__":
    main()
