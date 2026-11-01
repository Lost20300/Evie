import json

import pytest

from orion import game
from orion.game import GAME_EXIT_CODE, GameWatch, epic_game_folders, game_folders, steam_game_folders


def test_the_exit_code_is_not_a_crash_code():
    assert GAME_EXIT_CODE not in (0, 1)


def test_steam_libraries_on_other_drives_are_found(tmp_path):
    (tmp_path / "steamapps").mkdir()
    (tmp_path / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"D:\\\\SteamLibrary"\n\t}\n}\n', encoding="utf-8"
    )
    found = [str(folder) for folder in steam_game_folders(tmp_path)]
    assert str(tmp_path / "steamapps" / "common") in found and r"D:\SteamLibrary\steamapps\common" in found


def test_a_missing_steam_is_not_a_problem(tmp_path):
    assert steam_game_folders(tmp_path / "none") == [tmp_path / "none" / "steamapps" / "common"]


def test_epic_games_are_found_but_not_its_other_apps(tmp_path):
    rows = {
        "a.item": {"AppCategories": ["public", "games"], "InstallLocation": r"D:\Epic\Fortnite"},
        "b.item": {"AppCategories": ["software"], "InstallLocation": r"D:\Epic\Twinmotion"},
    }
    for name, data in rows.items():
        (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "broken.item").write_text("not json", encoding="utf-8")
    assert [str(folder) for folder in epic_game_folders(tmp_path)] == [r"D:\Epic\Fortnite"]


def test_folders_cannot_match_a_longer_name(monkeypatch):
    monkeypatch.setattr("orion.game.OTHER_GAME_FOLDERS", (r"C:\Games",))
    monkeypatch.setattr("orion.game.steam_game_folders", lambda: [])
    monkeypatch.setattr("orion.game.epic_game_folders", lambda: [])
    assert game_folders() == ["c:\\games\\"]


@pytest.fixture
def pc(monkeypatch):
    class PC:
        steam = False
        programs: list[str] = []
        full_screen = False
        settings = ([], [])

    state = PC()
    monkeypatch.setattr("orion.game.steam_app_running", lambda: state.steam)
    monkeypatch.setattr("orion.game.running_programs", lambda: state.programs)
    monkeypatch.setattr("orion.game.exclusive_full_screen", lambda: state.full_screen)
    monkeypatch.setattr("orion.game.game_folders", lambda: ["c:\\steam\\steamapps\\common\\", "c:\\xboxgames\\"])
    monkeypatch.setattr("orion.game.read_settings", lambda: state.settings)
    return state


def test_nothing_running_means_no_game(pc):
    pc.programs = [r"C:\Windows\explorer.exe", r"C:\Program Files\Google\Chrome\Application\chrome.exe"]
    assert GameWatch().running() is None


def test_steams_record_is_enough_even_if_anti_cheat_hides_the_process(pc):
    pc.steam = True
    assert GameWatch().running() == "a Steam game"


def test_a_process_in_a_game_folder_counts(pc):
    pc.programs = [r"C:\Steam\steamapps\common\Apex Legends\r5apex.exe"]
    assert GameWatch().running() == "r5apex"


def test_a_game_outside_any_folder_is_caught_by_exclusive_full_screen(pc):
    pc.full_screen = True
    assert GameWatch().running() == "a full-screen game"


def test_steam_itself_is_not_a_game(pc):
    pc.programs = [r"C:\Steam\steam.exe", r"C:\Steam\bin\cef\steamwebhelper.exe"]
    assert GameWatch().running() is None


def test_tools_in_game_folders_do_not_count(pc):
    pc.programs = [r"C:\Steam\steamapps\common\Steamworks Shared\_CommonRedist\x.exe"]
    assert GameWatch().running() is None


def test_he_can_add_a_game(pc):
    pc.settings = (["minecraft"], [])
    pc.programs = [r"C:\Users\jean\AppData\Roaming\.minecraft\runtime\javaw.exe"]
    assert GameWatch().running() == "javaw"


def test_he_can_rule_something_out(pc):
    pc.settings = ([], ["soundpad"])
    pc.programs = [r"C:\Steam\steamapps\common\Soundpad\Soundpad.exe"]
    assert GameWatch().running() is None


def test_her_listening_loop_only_checks_every_few_seconds(pc):
    pc.steam = True
    watch = GameWatch()
    assert watch.game_started() == "a Steam game" and watch.game_started() is None


def test_a_game_installed_later_is_noticed(pc, monkeypatch):
    watch = GameWatch()
    monkeypatch.setattr("orion.game.game_folders", lambda: ["c:\\newgames\\"])
    pc.programs = [r"C:\NewGames\new.exe"]
    assert watch.running() is None
    watch.refresh_at = 0
    assert watch.running() == "new"


def test_she_waits_for_real_quiet_before_coming_back(pc, monkeypatch):
    sleeps = []
    results = iter(["game", None, None, "game", None, None, None, None])
    monkeypatch.setattr("orion.game.time.sleep", sleeps.append)
    monkeypatch.setattr(GameWatch, "running", lambda self: next(results))
    game.wait_until_game_ends()
    # The game coming back after 10 quiet seconds starts the count again.
    assert len(sleeps) == 8
