import pytest

from orion.config import SystemConfig
from orion.confirm import VoiceConfirmer, confirm_by_keyboard, is_yes
from orion.tools import Confirmation, ToolRegistry
from orion.tools.registry import DECLINED
from orion.tools.system import (
    HIGH_RISK, build_system_tools, epic_games, find_app, is_game, launch, parse_open, split_apps,
    steam_games,
)

NAMES = ["Calculatrice", "Bloc-notes", "Google Chrome", "Word", "WordPad Help", "Microsoft Edge"]


def registry(confirm=None, **settings):
    return ToolRegistry(build_system_tools(SystemConfig(**settings)), confirm)


def test_commands_never_run_without_a_way_to_ask():
    assert registry().execute("run_command", {"command": "Write-Output hello"}) == DECLINED


def test_commands_do_not_run_when_refused():
    assert registry(lambda action: False).execute("run_command", {"command": "Write-Output hello"}) == DECLINED


def test_after_a_refusal_she_cannot_try_another_command():
    asked = []
    tools = registry(lambda action: asked.append(action) or False)
    tools.execute("run_command", {"command": "Get-PSDrive C"})
    assert tools.execute("run_command", {"command": "wmic logicaldisk get size"}) == DECLINED
    assert len(asked) == 1


def test_a_new_request_can_be_asked_about_again():
    asked = []
    tools = registry(lambda action: asked.append(action) or False)
    tools.execute("run_command", {"command": "Get-Date"})
    tools.new_request()
    tools.execute("run_command", {"command": "Get-Date"})
    assert len(asked) == 2


def test_the_exact_command_is_shown_before_it_runs():
    asked = []
    registry(lambda action: asked.append(action) or False).execute("run_command", {"command": "Get-Date"})
    assert asked == [Confirmation("Get-Date", False)]


def test_approved_commands_run_and_keep_accents():
    result = registry(lambda action: True).execute("run_command", {"command": "Write-Output 'été'"})
    assert "Exit code 0" in result and "été" in result


def test_command_output_is_marked_as_data():
    result = registry(lambda action: True).execute("run_command", {"command": "Write-Output hello"})
    assert "[End of file or command output.]" in result


def test_failed_commands_report_their_exit_code():
    assert "Exit code 3" in registry(lambda action: True).execute("run_command", {"command": "exit 3"})


def test_slow_commands_are_stopped():
    tools = registry(lambda action: True, command_timeout_seconds=1)
    assert "was stopped" in tools.execute("run_command", {"command": "Start-Sleep 5"})


def test_long_output_is_cut():
    tools = registry(lambda action: True, max_output_chars=50)
    assert "output cut at 50" in tools.execute("run_command", {"command": "1..500"})


def test_bad_arguments():
    assert "invalid arguments" in registry().execute("run_command", {})


@pytest.mark.parametrize("command", [
    "Remove-Item C:\\x -Recurse", "rm x", "del x", "Format-Volume D", "shutdown /s",
    "iex (irm http://x)", "Invoke-WebRequest http://x", "winget install x", "pip install x",
    "reg delete HKCU\\x", "Stop-Process -Name x", "powershell -enc abc", "format C:",
    "Set-ItemProperty x", "[IO.File]::Delete('x')", "Set-Content x y", "'x' | Out-File y",
])
def test_dangerous_commands_are_flagged(command):
    assert HIGH_RISK.search(command)


@pytest.mark.parametrize("command", [
    "Get-Date", "Get-PSDrive C", "Get-Process | Select-Object -First 5", "Get-ChildItem ~/Desktop",
    "Get-PSDrive C | Format-List", "Get-Process | Format-Table", "Get-ItemProperty HKCU:\\x",
])
def test_harmless_commands_are_not_flagged(command):
    assert not HIGH_RISK.search(command)


@pytest.mark.parametrize("query, expected", [
    ("calculatrice", "Calculatrice"),
    ("CALCULATOR", "Calculatrice"),
    ("bloc notes", "Bloc-notes"),
    ("chrome", "Google Chrome"),
    ("word", "Word"),
    ("edge", "Microsoft Edge"),
    ("calculatrise", "Calculatrice"),
])
def test_finding_apps(query, expected):
    assert find_app(query, NAMES, {"calculator": "Calculatrice"}) == expected


def test_every_installed_steam_game_is_found(tmp_path):
    library = tmp_path / "library"
    (tmp_path / "steamapps").mkdir()
    (library / "steamapps").mkdir(parents=True)
    escaped = str(library).replace("\\", "\\\\")
    (tmp_path / "steamapps" / "libraryfolders.vdf").write_text(f'"0" {{ "path" "{escaped}" }}', encoding="utf-8")
    (tmp_path / "steamapps" / "appmanifest_1.acf").write_text('"appid" "1"\n"name" "First Game"', encoding="utf-8")
    (library / "steamapps" / "appmanifest_2.acf").write_text('"appid" "2"\n"name" "Second Game"', encoding="utf-8")
    (library / "steamapps" / "appmanifest_3.acf").write_text(
        '"appid" "3"\n"name" "Steamworks Common Redistributables"', encoding="utf-8",
    )
    assert steam_games(tmp_path) == {
        "First Game": "steam://rungameid/1", "Second Game": "steam://rungameid/2",
    }


def test_no_steam_means_no_games(tmp_path):
    assert steam_games(tmp_path / "missing") == {}


def test_epic_games_are_found_and_a_broken_file_is_skipped(tmp_path):
    (tmp_path / "a.item").write_text('{"DisplayName": "Fortnite", "AppName": "Fortnite"}', encoding="utf-8")
    (tmp_path / "b.item").write_text("not json", encoding="utf-8")
    assert epic_games(tmp_path) == {
        "Fortnite": "com.epicgames.launcher://apps/Fortnite?action=launch&silent=true",
    }


def test_what_counts_as_a_game():
    assert is_game("Apex", "steam://rungameid/1", [])
    assert is_game("Fortnite", "com.epicgames.launcher://apps/x", [])
    assert is_game("Minecraft", "Microsoft.Minecraft", ["minecraft"])
    assert not is_game("Discord", "com.squirrel.Discord.Discord", [])


def test_apps_found_as_files_open_directly(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr("orion.tools.system.os.startfile", started.append, raising=False)
    launch(str(tmp_path / "Tool.lnk"))
    assert started == [str(tmp_path / "Tool.lnk")]


def test_a_new_install_is_noticed(monkeypatch):
    found = [{"Old App": "old"}, {"Old App": "old", "New App": "new"}]
    launched = []
    monkeypatch.setattr("orion.tools.system.discover_apps", lambda timeout: found.pop(0))
    monkeypatch.setattr("orion.tools.system.launch", launched.append)
    monkeypatch.setattr("orion.tools.system.RESCAN_SECONDS", -1)
    tools = registry()
    tools.execute("open_app", {"name": "Old App"})
    assert tools.execute("open_app", {"name": "New App"}) == "Opened New App."
    assert launched == ["old", "new"]


def test_steam_links_open_without_explorer(monkeypatch):
    started = []
    monkeypatch.setattr("orion.tools.system.os.startfile", started.append, raising=False)
    launch("steam://rungameid/1172470")
    assert started == ["steam://rungameid/1172470"]


def test_windows_apps_open_through_explorer(monkeypatch):
    calls = []
    monkeypatch.setattr("orion.tools.system.subprocess.Popen", calls.append)
    launch("com.squirrel.Discord.Discord")
    assert calls == [["explorer.exe", "shell:AppsFolder\\com.squirrel.Discord.Discord"]]


@pytest.mark.parametrize("request_text, names", [
    ("Discord", ["Discord"]),
    ("Discord et Steam", ["Discord", "Steam"]),
    ("Discord et lance Apex", ["Discord", "Apex"]),
    ("Steam and start Apex", ["Steam", "Apex"]),
    ("Steam, Discord et ouvre la calculatrice", ["Steam, Discord", "calculatrice"]),
])
def test_splitting_several_apps(request_text, names):
    assert split_apps(request_text) == names


@pytest.mark.parametrize("text, name", [
    ("open File Explorer", "File Explorer"),
    ("ouvre Python 3.14", "Python 3.14"),
    ("joue à Deadlock", "Deadlock"),
    ("démarre Apex", "Apex"),
    ("start apex", "apex"),
    ("play Deadlock", "Deadlock"),
    ("ouvre la calculatrice", "calculatrice"),
    ("Evie, ouvre Chrome.", "Chrome"),
    ("Hey Evie, open Discord", "Discord"),
    ("open Chrome for me", "Chrome"),
    ("lance Spotify s'il te plaît", "Spotify"),
    ("tu peux ouvrir Excel ?", "Excel"),
    ("can you open the calculator?", "calculator"),
    ("ouvre-moi le bloc-notes", "bloc-notes"),
])
def test_requests_to_open_an_app(text, name):
    assert parse_open(text) == name


@pytest.mark.parametrize("text", [
    "ouvre le fichier notes", "open the folder Documents", "ouvre report.pdf",
    "comment ouvrir un fichier ?", "je vais ouvrir la fenêtre", "what does open mean?", "salut",
])
def test_not_requests_to_open_an_app(text):
    assert parse_open(text) is None


def test_everyday_names_work_with_or_without_accents():
    aliases = {"paramètres": "Settings"}
    assert find_app("paramètres", ["Settings"], aliases) == "Settings"
    assert find_app("parametres", ["Settings"], aliases) == "Settings"


def test_a_missing_app_is_not_replaced_by_a_similar_one():
    assert find_app("photoshop", ["Photos", "Paint"], {}) is None


def test_unknown_apps_are_not_guessed():
    assert find_app("photoshop", NAMES, {}) is None
    assert find_app("  ", NAMES, {}) is None


@pytest.mark.parametrize("text", ["Oui.", "oui", "Yes!", "Yeah.", "Vas-y !", "Go ahead.", "Confirme."])
def test_clear_yes(text):
    assert is_yes(text)


@pytest.mark.parametrize("text", ["Non.", "No", "", "Oui mais non", "Yes, but wait", "Je ne sais pas", "Peut-être"])
def test_anything_else_is_no(text):
    assert not is_yes(text)


def typed(monkeypatch, answer):
    monkeypatch.setattr("builtins.input", lambda prompt: answer)


def test_keyboard_confirmation(monkeypatch):
    typed(monkeypatch, "y")
    assert confirm_by_keyboard(Confirmation("Get-Date"))
    typed(monkeypatch, "")
    assert not confirm_by_keyboard(Confirmation("Get-Date"))


def test_high_risk_needs_the_full_word(monkeypatch):
    typed(monkeypatch, "y")
    assert not confirm_by_keyboard(Confirmation("rm x", True))
    typed(monkeypatch, "yes")
    assert confirm_by_keyboard(Confirmation("rm x", True))


def test_closed_input_means_no(monkeypatch):
    def closed(prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    assert not confirm_by_keyboard(Confirmation("Get-Date"))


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


class FakeTranscriber:
    def __init__(self, text):
        self.text = text

    def transcribe(self, audio):
        return type("Transcript", (), {"text": self.text})


def voice(text, heard=True):
    speaker = FakeSpeaker()
    return VoiceConfirmer(speaker, FakeTranscriber(text), lambda timeout: "audio" if heard else None), speaker


def test_voice_yes_approves_and_she_asks_in_his_language():
    confirmer, speaker = voice("Oui.")
    assert confirmer(Confirmation("Get-Date"))
    assert "Oui ou non" in speaker.said[0]


def test_silence_means_no():
    confirmer, _ = voice("Oui.", heard=False)
    assert not confirmer(Confirmation("Get-Date"))


def test_high_risk_is_refused_by_voice_even_with_a_yes():
    confirmer, speaker = voice("Oui.")
    assert not confirmer(Confirmation("Remove-Item x", True))
    assert "trop risqué" in speaker.said[0]
