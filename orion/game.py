"""Notices when a game is running, so Evie can get out of the way completely.

Evie closes herself for the whole game. This file is all that stays running, so it
uses nothing but the standard library and PyYAML, and it sleeps between checks:
python -m orion.game waits for the game to end, and Evie.bat then restarts her.

Three signals, because none is enough alone. Anti-cheat can hide a game's process,
Steam only knows its own games, and most games no longer use exclusive full screen.
"""

import ctypes
import json
import re
import time
import winreg
from ctypes import wintypes
from pathlib import Path

import yaml

CONFIG_FILE = Path(__file__).resolve().parent.parent / "config.yaml"
# Tells Evie.bat this was no crash: wait for the game, then bring her back.
GAME_EXIT_CODE = 42
CHECK_SECONDS = 5
# Quiet this long means it's over, not just a launcher handing over to the game.
AFTER_GAME_SECONDS = 20
REFRESH_SECONDS = 600
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
EXCLUSIVE_FULL_SCREEN = 3  # QUNS_RUNNING_D3D_FULL_SCREEN
WINDOW_TITLE = "Evie"

STEAM_FOLDER = Path(r"C:\Program Files (x86)\Steam")
EPIC_MANIFESTS = Path(r"C:\ProgramData\Epic\EpicGamesLauncher\Data\Manifests")
OTHER_GAME_FOLDERS = (
    r"C:\XboxGames",
    r"C:\Program Files\EA Games",
    r"C:\Riot Games",
    r"C:\Program Files\Riot Games",
    r"C:\Program Files (x86)\GOG Galaxy\Games",
    r"C:\Program Files (x86)\Ubisoft\Ubisoft Game Launcher\games",
)
# In those folders, but they run with no game open.
NEVER_GAMES = ("riot client", "steamworks", "steam controller", "redistributable", "steamvr", "wallpaper engine")


def steam_game_folders(steam_folder: Path = STEAM_FOLDER) -> list[Path]:
    libraries = [steam_folder]
    try:
        text = (steam_folder / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8", errors="ignore")
        libraries += [Path(found.replace("\\\\", "\\")) for found in re.findall(r'"path"\s+"([^"]+)"', text)]
    except OSError:
        pass
    return [library / "steamapps" / "common" for library in libraries]


def epic_game_folders(manifests: Path = EPIC_MANIFESTS) -> list[Path]:
    folders = []
    for manifest in manifests.glob("*.item"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8", errors="ignore"))
        except (OSError, ValueError):
            continue
        if "games" in data.get("AppCategories", []) and data.get("InstallLocation"):
            folders.append(Path(data["InstallLocation"]))
    return folders


def game_folders() -> list[str]:
    """Lowercase, ending in a slash, so "C:\\Games" can't match "C:\\GamesTools"."""
    folders = [*steam_game_folders(), *epic_game_folders(), *map(Path, OTHER_GAME_FOLDERS)]
    return sorted({str(folder).lower().rstrip("\\") + "\\" for folder in folders})


def steam_app_running() -> bool:
    """Steam's own record, which anti-cheat can't hide from us."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            return winreg.QueryValueEx(key, "RunningAppID")[0] != 0
    except OSError:
        return False


def running_programs() -> list[str]:
    """The full path of every process Windows lets us see."""
    psapi = ctypes.WinDLL("psapi")
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    ids = (wintypes.DWORD * 4096)()
    needed = wintypes.DWORD()
    psapi.EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(needed))
    paths = []
    for process_id in ids[: needed.value // ctypes.sizeof(wintypes.DWORD)]:
        process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
        if not process:
            continue
        path = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(path))
        if kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size)):
            paths.append(path.value)
        kernel32.CloseHandle(process)
    return paths


def exclusive_full_screen() -> bool:
    """Catches games in no known folder. Not "busy", which any full-screen window sets, her own included."""
    state = ctypes.c_int()
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
    if state.value != EXCLUSIVE_FULL_SCREEN:
        return False
    title = ctypes.create_unicode_buffer(64)
    ctypes.windll.user32.GetWindowTextW(ctypes.windll.user32.GetForegroundWindow(), title, 64)
    return title.value != WINDOW_TITLE


def read_settings() -> tuple[list[str], list[str]]:
    """Only these two settings, read directly: Evie's full config loader is too heavy to keep here."""
    system = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8")).get("system", {})
    return (
        [name.lower() for name in system.get("games") or []],
        [name.lower() for name in system.get("not_games") or []],
    )


class GameWatch:
    def __init__(self):
        self.names, self.not_games = read_settings()
        self.folders = game_folders()
        self.refresh_at = time.monotonic() + REFRESH_SECONDS
        self.next_check = 0.0

    def running(self) -> str | None:
        """What's being played, or None."""
        if time.monotonic() >= self.refresh_at:
            self.__init__()  # a game installed since she started
        if steam_app_running():
            return "a Steam game"
        ignored = (*NEVER_GAMES, *self.not_games)
        for path in running_programs():
            lowered = path.lower()
            if any(word in lowered for word in ignored):
                continue
            if lowered.startswith(tuple(self.folders)) or any(name in lowered for name in self.names):
                return Path(path).stem
        return "a full-screen game" if exclusive_full_screen() else None

    def game_started(self) -> str | None:
        """Throttled, since her listening loop calls this about 30 times a second."""
        now = time.monotonic()
        if now < self.next_check:
            return None
        self.next_check = now + CHECK_SECONDS
        return self.running()


def wait_until_game_ends() -> None:
    watch = GameWatch()
    quiet = 0
    while quiet < AFTER_GAME_SECONDS:
        time.sleep(CHECK_SECONDS)
        quiet = 0 if watch.running() else quiet + CHECK_SECONDS


if __name__ == "__main__":
    wait_until_game_ends()
