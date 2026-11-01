"""Starts Evie with no console window, or shows her if she's already running.

Closing a console window closes everything in it, so she has none. Evie.bat runs
this first, and this runs Evie.bat again to do the real work with nothing to close.
It only uses the standard library and PyYAML, so a double-click answers at once.
"""

import ctypes
import http.client
import subprocess
from pathlib import Path

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LAUNCHER = PROJECT_ROOT / "Evie.bat"
CONFIG_FILE = PROJECT_ROOT / "config.yaml"
DEFAULT_PORT = 8770
ANY_PROCESS = -1  # ASFW_ANY


def read_port() -> int:
    """Only this setting, read directly: Evie's full config loader is too heavy for this."""
    settings = yaml.safe_load(CONFIG_FILE.read_text(encoding="utf-8"))
    return settings.get("ui", {}).get("port", DEFAULT_PORT)


def show_running(port: int) -> bool:
    """Starting her while she's running means he's looking for her."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", "/show")
        return connection.getresponse().status == 204
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def main() -> None:
    # Windows only lets the program he just started come to the front, and her
    # window is a few programs further down the chain.
    ctypes.windll.user32.AllowSetForegroundWindow(ANY_PROCESS)
    if not show_running(read_port()):
        subprocess.Popen(["cmd", "/c", str(LAUNCHER), "hidden"], creationflags=subprocess.CREATE_NO_WINDOW)


if __name__ == "__main__":
    main()
