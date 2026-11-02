"""open_app and run_command: the tools that act on the computer."""

import base64
import difflib
import json
import os
import re
import subprocess
import tempfile
import time
import winreg
from pathlib import Path

from pydantic import BaseModel, Field

from ..config import SystemConfig
from ..game import EPIC_MANIFESTS, STEAM_FOLDER
from ..wake import normalize
from .registry import Confirmation, Tool, ToolError, as_data

# Windows PowerShell's output defaults to the console's old code page, which garbles accents.
UTF8_OUTPUT = "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
HIDDEN_APPS = re.compile(r"uninstall|désinstall|desinstall", re.IGNORECASE)

# Deletes, installs, downloads and changes to the system. A regex can't catch
# everything, so ordinary commands still need approval: this only raises the bar.
HIGH_RISK = re.compile(
    r"remove-item|\b(rm|del|erase|rd|rmdir|ri)\b|move-item|\b(mv|move)\b|clear-content|"
    r"format-volume|\bformat\s+[a-z]:|diskpart|clear-disk|\breg(\.exe)?\s+(delete|add)|"
    r"(set|new|remove|rename)-item|\[(system\.)?io\.|out-file|set-content|add-content|bcdedit|"
    r"set-executionpolicy|set-mppreference|shutdown|restart-computer|stop-computer|"
    r"invoke-expression|\biex\b|invoke-webrequest|\biwr\b|invoke-restmethod|\birm\b|"
    r"\bcurl\b|\bwget\b|bitstransfer|encodedcommand|-enc\b|start-process|\bsaps\b|"
    r"\bnet\s+user|-localuser|takeown|icacls|\bsc(\.exe)?\s+|stop-service|stop-process|"
    r"\bkill\b|taskkill|\bwinget\b|\bchoco\b|\bpip\b|\bnpm\b|install-|uninstall|schtasks",
    re.IGNORECASE,
)


OPEN_REQUEST = re.compile(
    r"^\s*(?:(?:hey|ok|okay|salut|dis)\s*,?\s+)?(?:evie\s*[,:]?\s*)?"
    r"(?:(?:please|s['’]il te pla[iî]t|peux-tu|tu peux|can you|could you|just|juste)\s*,?\s*)?"
    r"(?:ouvre|ouvrir|rouvre|r[ée]ouvre|lance|lancer|relance|d[ée]marre|d[ée]marrer|joue [àa]|jouer [àa]|"
    r"open|reopen|launch|start|run|play)"
    r"(?:\s*-?\s*moi)?\s+"
    r"(?:l['’]appli(?:cation)?\s+|the app(?:lication)?\s+|the\s+|my\s+|this\s+|that\s+|mon\s+|ma\s+|la\s+|le\s+|"
    r"ce\s+|cette\s+|l['’]\s*)?"
    r"(.+?)\s*(?:pour moi|for me|s['’]il te pla[iî]t|please)?\s*[.!?]*$",
    re.IGNORECASE,
)
# "ouvre Discord et lance Apex" is two requests in one sentence.
NEXT_APP = re.compile(
    r"\s+(?:et|and|puis|then|,)\s+(?:ensuite\s+)?(?:(?:ouvre|lance|d[ée]marre|open|launch|start|run|play)\s+)?"
    r"(?:the\s+|my\s+|mon\s+|ma\s+|la\s+|le\s+|l['’]\s*)?",
    re.IGNORECASE,
)
GAME_NOTE = "This is a game."
STEAM_GAME_LINK = "steam://rungameid/"
EPIC_GAME_LINK = "com.epicgames.launcher://apps/"
STEAM_TOOLS = re.compile(r"redistributable|proton|steam linux runtime|steamworks", re.IGNORECASE)
APP_PATHS = r"Software\Microsoft\Windows\CurrentVersion\App Paths"
RESCAN_SECONDS = 60
NOT_AN_APP = re.compile(
    r"^(fichier|dossier|document|file(?! explorer)|folder|pdf|photo|image|lien|link|site)\b"
    r"|\.[a-z]\w{1,3}$",  # report.pdf is a file, but Python 3.14 is an app
    re.IGNORECASE,
)


def parse_open(text: str) -> str | None:
    """The app's name in "ouvre Chrome". Files and folders are left to the LLM and its tools."""
    match = OPEN_REQUEST.match(text)
    if not match or NOT_AN_APP.search(match.group(1)):
        return None
    return match.group(1)


def split_apps(request: str) -> list[str]:
    return [name for name in NEXT_APP.split(request) if name]


class OpenAppArgs(BaseModel):
    name: str = Field(description="The app's name, for example Chrome, Discord or calculator")


class RunCommandArgs(BaseModel):
    command: str = Field(description="One Windows PowerShell command")
    admin: bool = Field(False, description="True only if the command needs administrator rights")


def powershell(command: str, timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", UTF8_OUTPUT + command],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        cwd=Path.home(),
    )


def list_apps(timeout: int) -> dict[str, str]:
    """Every app in the Start menu, by name. Includes Store apps, unlike a file search."""
    result = powershell("Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress", timeout)
    if result.returncode != 0:
        raise ToolError(f"Could not list the apps: {result.stderr.strip()}")
    return {
        app["Name"]: app["AppID"]
        for app in json.loads(result.stdout)
        if not HIDDEN_APPS.search(app["Name"])
    }


def desktop_shortcuts() -> dict[str, str]:
    folders = [Path.home() / "Desktop", Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop"]
    shortcuts = [item for folder in folders if folder.is_dir() for item in folder.iterdir()]
    return {
        item.stem: str(item) for item in shortcuts
        if item.suffix.lower() in (".lnk", ".url") and not HIDDEN_APPS.search(item.stem)
    }


def registered_programs() -> dict[str, str]:
    """Programs that told Windows where they live, under "App Paths"."""
    programs: dict[str, str] = {}
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(root, APP_PATHS) as key:
                for index in range(winreg.QueryInfoKey(key)[0]):
                    name = winreg.EnumKey(key, index)
                    with winreg.OpenKey(key, name) as entry:
                        path = winreg.QueryValue(entry, None).strip('"')
                    if path.lower().endswith(".exe") and Path(path).exists():
                        programs[Path(name).stem] = path
        except OSError:
            continue  # this root has no such key, or an entry can't be read
    return programs


def steam_games(steam_folder: Path = STEAM_FOLDER) -> dict[str, str]:
    """Every installed Steam game, from Steam's own files, shortcut or not."""
    libraries = [steam_folder]
    settings = steam_folder / "steamapps" / "libraryfolders.vdf"
    if settings.exists():
        text = settings.read_text(encoding="utf-8", errors="replace")
        libraries += [Path(path.replace("\\\\", "\\")) for path in re.findall(r'"path"\s+"([^"]+)"', text)]

    games: dict[str, str] = {}
    for library in dict.fromkeys(libraries):
        for manifest in (library / "steamapps").glob("appmanifest_*.acf"):
            text = manifest.read_text(encoding="utf-8", errors="replace")
            app_id = re.search(r'"appid"\s+"(\d+)"', text)
            name = re.search(r'"name"\s+"([^"]+)"', text)
            if app_id and name and not STEAM_TOOLS.search(name.group(1)):
                games[name.group(1)] = f"{STEAM_GAME_LINK}{app_id.group(1)}"
    return games


def epic_games(manifests: Path = EPIC_MANIFESTS) -> dict[str, str]:
    games: dict[str, str] = {}
    for manifest in manifests.glob("*.item"):
        try:
            data = json.loads(manifest.read_text(encoding="utf-8", errors="replace"))
            games[data["DisplayName"]] = f"{EPIC_GAME_LINK}{data['AppName']}?action=launch&silent=true"
        except (ValueError, KeyError):
            continue  # one damaged file shouldn't hide the other games
    return games


def discover_apps(timeout: int) -> dict[str, str]:
    """Everything that can be opened. Later sources win, so games keep their game links."""
    return {
        **registered_programs(), **desktop_shortcuts(), **list_apps(timeout),
        **epic_games(), **steam_games(),
    }


def find_app(query: str, names: list[str], aliases: dict[str, str]) -> str | None:
    plain_aliases = {normalize(alias): name for alias, name in aliases.items()}
    wanted = normalize(plain_aliases.get(normalize(query.strip()), query)).strip()
    if not wanted:
        return None
    by_normal_name = {normalize(name): name for name in names}
    if wanted in by_normal_name:
        return by_normal_name[wanted]
    # Shortest match wins, so "word" finds Word before "Wordpad Help".
    starts = [n for n in by_normal_name if n.startswith(wanted)]
    contains = [n for n in by_normal_name if wanted in n]
    # A high cutoff forgives typos without turning Photoshop into Photos.
    matches = starts or contains or difflib.get_close_matches(wanted, by_normal_name, 1, 0.85)
    return by_normal_name[min(matches, key=len)] if matches else None


def is_game(name: str, app_id: str, games: list[str]) -> bool:
    return app_id.startswith((STEAM_GAME_LINK, EPIC_GAME_LINK)) or normalize(name) in map(normalize, games)


def launch(app_id: str) -> None:
    # Games are links like steam://rungameid/1172470, and other finds are file paths.
    # Only Start menu apps and Store apps need explorer to open them.
    if "://" in app_id or Path(app_id).is_absolute():
        os.startfile(app_id)
    else:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])


def elevated_launcher(command: str, output_file: str) -> str:
    """PowerShell that runs a command as administrator, behind Windows' own prompt.

    Evie stays a normal program. Only this one command gets the rights, and only
    if Jean accepts the prompt, so no setting on the computer changes.
    """
    script = f"& {{ {command} }} *> '{output_file}'"
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    return (
        "$process = Start-Process powershell -Verb RunAs -Wait -PassThru -WindowStyle Hidden "
        f"-ArgumentList '-NoProfile','-EncodedCommand','{encoded}'; exit $process.ExitCode"
    )


def run_as_admin(command: str, config: SystemConfig) -> str:
    with tempfile.TemporaryDirectory() as folder:
        output_file = Path(folder) / "output.txt"
        result = powershell(elevated_launcher(command, str(output_file)), config.command_timeout_seconds)
        if result.returncode != 0 and not output_file.exists():
            raise ToolError("The administrator request was refused or failed, so nothing ran.")
        # Windows PowerShell's *> writes UTF-16, unlike its normal output.
        output = output_file.read_text(encoding="utf-16", errors="replace") if output_file.exists() else ""
    return format_output(
        subprocess.CompletedProcess([], result.returncode, output, ""), config.max_output_chars
    )


def format_output(result: subprocess.CompletedProcess, limit: int) -> str:
    output = (result.stdout + result.stderr).strip() or "(no output)"
    if len(output) > limit:
        output = f"{output[:limit]}\n(output cut at {limit} characters)"
    return f"Exit code {result.returncode}\n{output}"


def build_system_tools(config: SystemConfig) -> list[Tool]:
    apps: dict[str, str] = {}
    scanned_at = [0.0]

    def scan() -> None:
        apps.clear()
        apps.update(discover_apps(config.command_timeout_seconds))
        scanned_at[0] = time.monotonic()

    def resolve(requested: str) -> str | None:
        # Only apps found on this computer can be opened, so a path from a document can't be.
        if not apps:
            scan()
        name = find_app(requested, list(apps), config.app_aliases)
        # She runs for days, so a miss may simply be something installed since the last look.
        if name is None and time.monotonic() - scanned_at[0] > RESCAN_SECONDS:
            scan()
            name = find_app(requested, list(apps), config.app_aliases)
        return name

    def is_installed(name: str) -> bool:
        """Whole words from the start of its name, so a song called "Rain" can't start Rainbow Six."""
        if not apps:
            scan()
        wanted = re.escape(normalize(name).strip())
        known = [*apps, *config.app_aliases, *config.games]
        return any(re.match(rf"{wanted}(?!\w)", normalize(app)) for app in known)

    def confirm_open(args: OpenAppArgs) -> Confirmation | None:
        if not config.confirm_before_opening:
            return None
        name = resolve(args.name)
        return Confirmation(f"Open {name}", spoken=name) if name else None

    def open_app(args: OpenAppArgs) -> str:
        name = resolve(args.name)
        if name is None:
            close = difflib.get_close_matches(args.name, list(apps), 5, 0.3)
            raise ToolError(f"No app called {args.name}. Closest: {', '.join(close) or 'none'}.")
        launch(apps[name])
        if is_game(name, apps[name], config.games):
            return f"Opened {name}. {GAME_NOTE}"
        return f"Opened {name}."

    def run_command(args: RunCommandArgs) -> str:
        try:
            if args.admin:
                return as_data(run_as_admin(args.command, config))
            result = powershell(args.command, config.command_timeout_seconds)
        except subprocess.TimeoutExpired:
            raise ToolError(f"The command took over {config.command_timeout_seconds} seconds and was stopped.")
        return as_data(format_output(result, config.max_output_chars))

    def confirm_command(args: RunCommandArgs) -> Confirmation:
        if args.admin:
            return Confirmation(f"AS ADMINISTRATOR: {args.command}", high_risk=True)
        return Confirmation(args.command, HIGH_RISK.search(args.command) is not None)

    return [
        Tool("open_app", "Open an app installed on this computer.", OpenAppArgs, open_app, confirm_open, is_installed),
        Tool(
            "run_command",
            "Run a Windows PowerShell command, for tasks no other tool can do, like deleting or "
            "moving files or checking the system. Call it straight away: the computer shows the "
            "user the exact command and asks for approval, so never ask them yourself first.",
            RunCommandArgs,
            run_command,
            confirm_command,
        ),
    ]
