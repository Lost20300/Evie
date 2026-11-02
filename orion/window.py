"""Hides and shows Evie's window, using Windows' own API through ctypes."""

import ctypes
import re
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

from .wake import REQUEST_END, normalize

SW_MINIMIZE = 6
SW_RESTORE = 9
WM_CLOSE = 0x0010
GW_OWNER = 4
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
CURRENT_SESSION = 0xFFFFFFFF
SESSION_INFO_EX = 25
SESSION_FLAGS_OFFSET = 16  # where WTSINFOEX keeps the locked flag
SESSION_LOCKED = 0
WINDOW_TITLE = "Evie"
# The desktop itself is a window, and asking it to close opens the shutdown dialog.
NEVER_CLOSE = {WINDOW_TITLE, "Program Manager"}
# Chrome's window class. Her console window is also titled "Evie", so the title isn't enough.
CHROME_CLASS = "Chrome_WidgetWin_1"

_START = (
    r"^\s*(?:(?:hey|ok|okay|dis)\s+)?(?:evie\s*[,:]?\s*)?"
    r"(?:(?:please|s['’]il te pla[iî]t|peux-tu|tu peux|can you|could you)\s*,?\s*)?"
)
HIDE = re.compile(
    _START + r"(?:cache[- ]toi|te cacher|disparais|r[ée]duis[- ]toi|montre(?:[- ]moi)? le bureau|"
    r"hide(?: yourself)?|minimi[sz]e(?: yourself)?|show(?: me)? the desktop)\b\W*$",
    re.IGNORECASE,
)
SHOW = re.compile(
    _START + r"(?:reviens|revenir|montre[- ]toi|affiche[- ]toi|come back|show yourself)\b\W*$",
    re.IGNORECASE,
)
# It has to end the sentence, so "shut down Chrome" isn't her going to sleep.
SLEEP = re.compile(
    r"(?:\bgo\s+(?:back\s+)?to\s+(?:sleep|bed)|\bgo\s+away|\byou\s+can\s+(?:go|leave|live)|\bgood\s?night|"
    r"\bshut\s+(?:yourself\s+)?down|\bturn\s+(?:yourself\s+)?off|\bi\s+don['’]?t\s+need\s+(?:you|your\s+help)|"
    r"\b(?:va|aller)\s+(?:te\s+)?(?:dormir|coucher|reposer)|\bendors[- ]toi|\bbonne\s+nuit|"
    r"\btu\s+peux\s+(?:partir|y\s+aller|t['’]en\s+aller|dormir)|"
    r"\b[ée]teins[- ]toi|\bferme[- ]toi|\bje\s+n['’]ai\s+(?:pas\s+|plus\s+)?besoin\s+de\s+toi)"
    r"(?:\s+(?:now|anymore|any\s+more|maintenant))?" + REQUEST_END,
    re.IGNORECASE,
)
ASKING = re.compile(
    _START + r"(?:how|why|what|when|where|should|do|does|did|can\s+i|comment|pourquoi|quand|o[uù]|est-ce\s+que\s+je)\b",
    re.IGNORECASE,
)
MAX_SLEEP_WORDS = 12


def wants_sleep(text: str) -> bool:
    """Telling her to go, not asking how to sleep better. A long sentence is about something else."""
    return len(text.split()) <= MAX_SLEEP_WORDS and bool(SLEEP.search(text)) and not ASKING.match(text)


def is_locked() -> bool:
    """Windows' own record for this session. If it can't say, she keeps working."""
    wts = ctypes.WinDLL("wtsapi32")
    wts.WTSQuerySessionInformationW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.c_int,
        ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.DWORD),
    ]
    wts.WTSFreeMemory.argtypes = [ctypes.c_void_p]
    info, size = ctypes.c_void_p(), wintypes.DWORD()
    if not wts.WTSQuerySessionInformationW(
        None, CURRENT_SESSION, SESSION_INFO_EX, ctypes.byref(info), ctypes.byref(size)
    ):
        return False
    flags = ctypes.c_long.from_address(info.value + SESSION_FLAGS_OFFSET).value
    wts.WTSFreeMemory(info)
    return flags == SESSION_LOCKED


def find_window() -> int | None:
    user32 = ctypes.windll.user32
    found: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def check(handle, _):
        title = ctypes.create_unicode_buffer(64)
        kind = ctypes.create_unicode_buffer(64)
        user32.GetWindowTextW(handle, title, 64)
        user32.GetClassNameW(handle, kind, 64)
        if title.value == WINDOW_TITLE and kind.value == CHROME_CLASS and user32.IsWindowVisible(handle):
            found.append(handle)
            return False
        return True

    user32.EnumWindows(check, 0)
    return found[0] if found else None


def hide_window() -> None:
    handle = find_window()
    if handle:
        ctypes.windll.user32.ShowWindow(handle, SW_MINIMIZE)


def show_window() -> None:
    handle = find_window()
    if handle:
        ctypes.windll.user32.ShowWindow(handle, SW_RESTORE)
        ctypes.windll.user32.SetForegroundWindow(handle)


def is_in_front() -> bool:
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    handle = find_window()
    return bool(handle) and user32.GetForegroundWindow() == handle


def close_own_window() -> None:
    handle = find_window()
    if handle:
        ctypes.windll.user32.PostMessageW(handle, WM_CLOSE, 0, 0)


@dataclass(frozen=True)
class AppWindow:
    handle: int
    title: str
    program: str


def program_of(handle: int) -> str:
    """The lowercase name of the program that owns a window, like "spotify"."""
    process_id = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(handle, ctypes.byref(process_id))
    process = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, process_id)
    if not process:
        return ""
    path = ctypes.create_unicode_buffer(1024)
    size = wintypes.DWORD(len(path))
    ctypes.windll.kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(size))
    ctypes.windll.kernel32.CloseHandle(process)
    return Path(path.value).stem.lower()


def app_windows() -> list[AppWindow]:
    """Every main window on screen, apart from hers and the desktop."""
    user32 = ctypes.windll.user32
    user32.GetWindow.restype = wintypes.HWND
    found: list[AppWindow] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def check(handle, _):
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(handle, title, 256)
        owned = user32.GetWindow(handle, GW_OWNER)
        if title.value and title.value not in NEVER_CLOSE and user32.IsWindowVisible(handle) and not owned:
            found.append(AppWindow(handle, title.value, program_of(handle)))
        return True

    user32.EnumWindows(check, 0)
    return found


def plain_name(text: str) -> str:
    """Apple Music's title has an invisible non-breaking space, so "Apple Music" didn't match it."""
    return " ".join(normalize(text).split())


def find_windows(name: str) -> list[AppWindow]:
    """By program first: Spotify's title is the song playing, not "Spotify".

    Programs have no spaces, so Apple Music is the program applemusic.
    """
    wanted = plain_name(name)
    windows = app_windows()
    return (
        [window for window in windows if wanted.replace(" ", "") in window.program]
        or [window for window in windows if wanted in plain_name(window.title)]
    )


def active_window() -> AppWindow | None:
    """The app he's using, for "close this". Never her own window or the desktop."""
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    handle = user32.GetForegroundWindow()
    return next((window for window in app_windows() if window.handle == handle), None)


def close_window(window: AppWindow) -> None:
    """The same as clicking X, so an app with unsaved work can still ask about it."""
    ctypes.windll.user32.PostMessageW(window.handle, WM_CLOSE, 0, 0)


def is_open(window: AppWindow) -> bool:
    user32 = ctypes.windll.user32
    return bool(user32.IsWindow(window.handle) and user32.IsWindowVisible(window.handle))
