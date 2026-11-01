"""Draws Evie's logo from the real orb page, as ui/evie.png and ui/evie.ico.

Chrome draws one large sphere and shrinks it to each size, so every icon is the
same picture. Run this again after changing how the orb looks.
Usage: python scripts/make_icon.py
"""

import base64
import html
import json
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from orion.web import chrome_path

ORB = (ROOT / "ui" / "orb.html").as_uri()
SIZES = [256, 64, 48, 32, 24, 16]


def render() -> dict[int, bytes]:
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        result = subprocess.run([
            chrome_path(),
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--force-device-scale-factor=1",
            "--window-size=800,800",
            "--virtual-time-budget=8000",
            f"--user-data-dir={Path(folder) / 'profile'}",
            "--dump-dom",
            f"{ORB}?icon=1&sizes={','.join(map(str, SIZES))}",
        ], check=True, capture_output=True, text=True, encoding="utf-8", timeout=120)
    found = re.search(r'data-icons="([^"]+)"', result.stdout)
    if not found:
        raise SystemExit("The page didn't produce any icons.")
    icons = json.loads(html.unescape(found.group(1)))
    return {
        int(size): base64.b64decode(url.split(",", 1)[1]) for size, url in icons.items()
    }


def build_ico(images: dict[int, bytes]) -> bytes:
    """An .ico is a small table of sizes followed by the images, which can be PNGs."""
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    table = b""
    for size, data in images.items():
        # In this format, a size of 0 means 256.
        table += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return header + table + b"".join(images.values())


def main() -> None:
    images = render()
    (ROOT / "ui" / "evie.png").write_bytes(images[256])
    (ROOT / "ui" / "evie.ico").write_bytes(build_ico(images))
    print("sizes:", {size: len(data) for size, data in sorted(images.items())})


if __name__ == "__main__":
    main()
