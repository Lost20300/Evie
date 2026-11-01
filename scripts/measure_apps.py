"""Checks every app she can find against "ouvre X". Nothing is launched.

Usage: python scripts/measure_apps.py
"""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from orion.config import load_config
from orion.tools.system import (
    desktop_shortcuts, discover_apps, epic_games, find_app, list_apps, parse_open,
    registered_programs, split_apps, steam_games,
)
from orion.wake import normalize


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    config = load_config()
    started = time.perf_counter()
    apps = discover_apps(30)
    print(f"Found {len(apps)} apps in {time.perf_counter() - started:.1f}s")
    print(f"  Start menu {len(list_apps(30))}, Desktop {len(desktop_shortcuts())}, "
          f"registered {len(registered_programs())}, Steam {len(steam_games())}, Epic {len(epic_games())}")
    print("  Steam games:", ", ".join(sorted(steam_games())))
    names = list(apps)
    aliases = config.system.app_aliases
    plain_aliases = {normalize(alias) for alias in aliases}

    wrong = []
    for name in names:
        for phrase in (f"ouvre {name}", f"Evie, lance {name}", f"open {name}", f"start {name}"):
            request = parse_open(phrase)
            if request is None:
                wrong.append((phrase, "not understood"))
                continue
            found = find_app(request, names, aliases)
            if found is None:
                found = [find_app(part, names, aliases) for part in split_apps(request)]
            # Two listings can be the same program, like "excel" and "Excel".
            same = apps.get(found) == apps[name] or normalize(str(found)) == normalize(name)
            if found != name and not same and normalize(name) not in plain_aliases:
                wrong.append((phrase, found))
    print(f"\nCorrect: {len(names) * 4 - len(wrong)}/{len(names) * 4}")
    for phrase, found in wrong[:40]:
        print(f"  {phrase!r} -> {found!r}")

    print("\nAsked the way people really say it:")
    for query in ("steam", "discord", "chrome", "word", "excel", "paint", "photos", "vs code", "visual studio code",
                  "terminal", "calculatrice", "explorateur", "paramètres", "gestionnaire des tâches", "overwatch",
                  "the first descendant", "deadlock", "panneau de configuration", "capture d'écran", "powerpoint"):
        print(f"  {query!r} -> {find_app(query, names, aliases)!r}")


if __name__ == "__main__":
    main()
