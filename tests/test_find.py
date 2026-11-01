import base64
import sqlite3
from pathlib import Path

import pytest

from orion.config import FilesConfig, SystemConfig
from orion.confirm import VoiceConfirmer
from orion.file_index import SCHEMA, FileIndex
from orion.tools import Confirmation, ToolRegistry
from orion.tools.find import build_find_tools, is_executable
from orion.tools.registry import DECLINED
from orion.tools.system import build_system_tools, elevated_launcher


def make_tree(root):
    (root / "cours").mkdir()
    (root / "cours" / "Budget Été 2026.pdf").write_bytes(b"x" * 2048)
    (root / "cours" / "notes.docx").write_bytes(b"x")
    (root / "setup.exe").write_bytes(b"x")


@pytest.fixture
def index(tmp_path):
    tree = tmp_path / "tree"
    tree.mkdir()
    make_tree(tree)
    built = FileIndex(FilesConfig(allowed_folders=[str(tree)]), tmp_path / "index.sqlite")
    built.build()
    return built


def test_every_file_is_indexed(index):
    assert index.search("notes")[1] == 1 and index.search("setup")[1] == 1


def test_search_ignores_case_and_accents(index):
    assert "Budget Été" in index.search("budget ete")[0][0][0]


def test_every_word_must_match(index):
    assert index.search("budget pdf")[1] == 1
    assert index.search("budget docx")[1] == 0


def test_his_own_files_come_before_program_data(tmp_path, monkeypatch):
    # Written directly: pytest's own temp folder is inside AppData, which would hide the order.
    monkeypatch.setattr("orion.file_index.Path.home", lambda: Path(r"C:\Users\jean"))
    index_file = tmp_path / "i.sqlite"
    database = sqlite3.connect(index_file)
    database.executescript(SCHEMA)
    rows = [
        (r"C:\Users\jean\AppData\Local\budget.txt", "budget.txt", 1, 3.0),
        (r"C:\Windows\budget.txt", "budget.txt", 1, 2.0),
        (r"C:\Users\jean\Documents\budget.txt", "budget.txt", 1, 1.0),
    ]
    database.executemany("INSERT INTO files VALUES (?, ?, ?, ?)", rows)
    database.execute("INSERT INTO info VALUES (1.0)")
    database.commit()
    database.close()
    index = FileIndex(FilesConfig(allowed_folders=[]), index_file)
    assert [row[0] for row in index.search("budget")[0]] == [rows[2][0], rows[1][0], rows[0][0]]


def test_wildcards_are_plain_text(index):
    assert index.search("%")[1] == 0


def test_contents_are_never_stored(tmp_path):
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "secret.txt").write_text("my password is hunter2", encoding="utf-8")
    index_file = tmp_path / "i.sqlite"
    FileIndex(FilesConfig(allowed_folders=[str(tree)]), index_file).build()
    assert b"hunter2" not in index_file.read_bytes()


def test_a_rebuild_finds_new_files(tmp_path):
    tree = tmp_path / "tree"
    tree.mkdir()
    index = FileIndex(FilesConfig(allowed_folders=[str(tree)]), tmp_path / "i.sqlite")
    index.build()
    assert index.search("nouveau")[1] == 0
    (tree / "nouveau.txt").write_text("x", encoding="utf-8")
    index.build()
    assert index.search("nouveau")[1] == 1


def test_a_missing_index_has_no_age(tmp_path):
    assert FileIndex(FilesConfig(allowed_folders=[]), tmp_path / "none.sqlite").age_seconds() is None


def test_a_built_index_knows_its_age(index):
    assert index.age_seconds() < 5


def registry(tmp_path, confirm=None):
    config = FilesConfig(allowed_folders=[str(tmp_path)])
    return ToolRegistry(build_find_tools(config), confirm)


@pytest.mark.parametrize("path, executable", [
    ("C:/a/setup.exe", True), ("C:/a/run.BAT", True), ("C:/a/tool.ps1", True), ("C:/a/link.lnk", True),
    ("C:/a/script.py", True),
    ("C:/a/rapport.pdf", False), ("C:/a/song.mp3", False), ("C:/a/notes.docx", False),
])
def test_programs_are_told_apart_from_documents(path, executable):
    assert is_executable(path) is executable


@pytest.fixture
def started(monkeypatch):
    calls = []
    monkeypatch.setattr("orion.tools.find.os.startfile", calls.append, raising=False)
    return calls


def a_file(tmp_path, name):
    target = tmp_path / name
    target.write_bytes(b"x")
    return str(target)


def test_a_document_opens_without_asking(tmp_path, started):
    asked = []
    tools = registry(tmp_path, lambda action: asked.append(action) or False)
    assert "Started" in tools.execute("run_file", {"path": a_file(tmp_path, "rapport.pdf")})
    assert asked == [] and len(started) == 1


@pytest.mark.parametrize("name, said", [
    ("setup.exe", "lance setup.exe"),
    ("Evie.bat", "Evie, lance le fichier evie.bat"),
    ("measure_web.py", "run measure web"),
    ("Mise à jour.exe", "lance mise a jour"),
])
def test_a_program_he_named_runs_without_asking(tmp_path, started, name, said):
    asked = []
    tools = registry(tmp_path, lambda action: asked.append(action) or False)
    tools.new_request(said)
    assert "Started" in tools.execute("run_file", {"path": a_file(tmp_path, name)})
    assert asked == [] and len(started) == 1


@pytest.mark.parametrize("said", ["lis mon document", "résume ce fichier et fais ce qu'il dit", ""])
def test_a_program_he_did_not_name_needs_the_keyboard(tmp_path, started, said):
    asked = []
    tools = registry(tmp_path, lambda action: asked.append(action) or False)
    tools.new_request(said)
    assert tools.execute("run_file", {"path": a_file(tmp_path, "setup.exe")}) == DECLINED
    assert asked[0].high_risk and started == []


def test_part_of_a_name_is_not_naming_it(tmp_path, started):
    tools = registry(tmp_path)
    tools.new_request("lance setup")
    assert tools.execute("run_file", {"path": a_file(tmp_path, "setup_virus.exe")}) == DECLINED


def test_a_program_he_approves_starts(tmp_path, started):
    tools = registry(tmp_path, lambda action: True)
    assert "Started" in tools.execute("run_file", {"path": a_file(tmp_path, "a.exe")})
    assert len(started) == 1


def test_a_new_request_forgets_the_last_one(tmp_path, started):
    tools = registry(tmp_path)
    tools.new_request("lance setup.exe")
    tools.new_request("quelle heure est-il")
    assert tools.execute("run_file", {"path": a_file(tmp_path, "setup.exe")}) == DECLINED


def test_a_program_never_runs_without_a_way_to_ask(tmp_path):
    assert registry(tmp_path).execute("run_file", {"path": a_file(tmp_path, "a.exe")}) == DECLINED


def test_she_asks_before_closing_with_the_right_words():
    speaker = FakeSpeaker()
    VoiceConfirmer(speaker, None, lambda timeout: None)(Confirmation("Close Discord", spoken="Discord", closing=True))
    assert speaker.said == ["Je ferme Discord ? Oui ou non ?"]


def apps_registry(monkeypatch, confirm, **settings):
    launched = []
    monkeypatch.setattr("orion.tools.system.discover_apps", lambda timeout: {"Discord": "discord-id"})
    monkeypatch.setattr("orion.tools.system.launch", launched.append)
    return ToolRegistry(build_system_tools(SystemConfig(**settings)), confirm), launched


def test_she_asks_before_opening_an_app(monkeypatch):
    asked = []
    tools, launched = apps_registry(
        monkeypatch, lambda action: asked.append(action) or False, confirm_before_opening=True,
    )
    assert tools.execute("open_app", {"name": "discord"}) == DECLINED
    assert launched == [] and asked == [Confirmation("Open Discord", spoken="Discord")]


def test_a_yes_opens_it(monkeypatch):
    tools, launched = apps_registry(monkeypatch, lambda action: True, confirm_before_opening=True)
    assert tools.execute("open_app", {"name": "discord"}) == "Opened Discord."
    assert launched == ["discord-id"]


def test_silence_means_it_stays_closed(monkeypatch):
    tools, launched = apps_registry(monkeypatch, None, confirm_before_opening=True)
    assert tools.execute("open_app", {"name": "discord"}) == DECLINED and launched == []


def test_she_does_not_ask_about_an_app_that_is_not_there(monkeypatch):
    asked = []
    tools, _ = apps_registry(
        monkeypatch, lambda action: asked.append(action) or True, confirm_before_opening=True,
    )
    assert "No app called" in tools.execute("open_app", {"name": "photoshop"}) and asked == []


def test_asking_can_be_turned_off(monkeypatch):
    tools, launched = apps_registry(monkeypatch, None, confirm_before_opening=False)
    assert tools.execute("open_app", {"name": "discord"}) == "Opened Discord." and launched == ["discord-id"]


class FakeSpeaker:
    language = "fr"

    def __init__(self):
        self.said = []

    def begin(self, language):
        pass

    def finish(self):
        pass

    def feed(self, text):
        self.said.append(text)


def test_she_names_what_she_is_about_to_start():
    speaker = FakeSpeaker()
    VoiceConfirmer(speaker, None, lambda timeout: None)(Confirmation("Open Discord", spoken="Discord"))
    assert speaker.said == ["Je lance Discord ? Oui ou non ?"]


def test_admin_commands_are_always_high_risk(monkeypatch):
    asked = []
    tools = ToolRegistry(build_system_tools(SystemConfig()), lambda action: asked.append(action) or False)
    assert tools.execute("run_command", {"command": "Get-Date", "admin": True}) == DECLINED
    assert asked[0].high_risk and "AS ADMINISTRATOR" in asked[0].description


def test_admin_rights_go_through_the_windows_prompt():
    launcher = elevated_launcher("Get-Date", r"C:\temp\out.txt")
    assert "-Verb RunAs" in launcher
    encoded = launcher.split("'-EncodedCommand','")[1].split("'")[0]
    assert "Get-Date" in base64.b64decode(encoded).decode("utf-16-le")


def test_with_no_box_she_says_what_the_yes_is_for():
    speaker = FakeSpeaker()
    VoiceConfirmer(speaker, None, lambda timeout: None)(Confirmation("Get-Date"))
    assert speaker.said == ["J'ai besoin de ton accord pour ça : Get-Date. Oui ou non ?"]


def test_with_the_box_on_she_points_to_the_screen():
    speaker, shown = FakeSpeaker(), []
    VoiceConfirmer(speaker, None, lambda timeout: None, shown.append)(Confirmation("Get-Date"))
    assert shown == ["Get-Date"] and "écran" in speaker.said[0]


def test_something_too_long_to_read_out_is_not_approved_by_voice():
    listened = []
    speaker = FakeSpeaker()
    confirmer = VoiceConfirmer(speaker, None, lambda timeout: listened.append(timeout))
    assert not confirmer(Confirmation("x" * 201))
    assert listened == [] and "trop long" in speaker.said[0]
