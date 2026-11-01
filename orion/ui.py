"""Evie's window: serves the orb locally and streams what she's doing to it.

Python's own HTTP server is enough, so there is no dependency. Events go out as
Server-Sent Events, a plain HTTP response that stays open and receives new lines.
"""

import json
import queue
import subprocess
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from .config import PROJECT_ROOT, UIConfig
from .corner import Corner
from .web import chrome_path
from .window import close_own_window, find_window, hide_window, is_in_front, show_window

ORB_FILE = PROJECT_ROOT / "ui" / "orb.html"
HUD_FILE = PROJECT_ROOT / "ui" / "hud.html"
PAGES = {"/orb.html": ORB_FILE, "/hud.html": HUD_FILE}
ICON_FILE = PROJECT_ROOT / "ui" / "evie.png"
WINDOW_PROFILE = PROJECT_ROOT / ".window-chrome"
EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
HEARTBEAT_SECONDS = 10
MIN_LEVEL_SECONDS = 0.05
# Speech rarely goes past this loudness, so it's treated as the top of the orb's range.
FULL_LEVEL_RMS = 0.15


def audio_level(samples: np.ndarray) -> float:
    if len(samples) == 0:
        return 0.0
    return min(1.0, float(np.sqrt(np.mean(samples ** 2))) / FULL_LEVEL_RMS)


class SingleInstanceServer(ThreadingHTTPServer):
    daemon_threads = True
    # Otherwise Windows lets a second Evie share the port, and both would listen to Jean.
    allow_reuse_address = False


class Interface:
    def __init__(self, config: UIConfig):
        self.config = config
        self.clients: list[queue.Queue] = []
        self.lock = threading.Lock()
        self.current_state = "idle"
        self.last_level = 0.0
        self.server: ThreadingHTTPServer | None = None
        self.window: subprocess.Popen | None = None
        self.kept_window = False
        self.corner = Corner(config)

    @property
    def port(self) -> int:
        return self.server.server_address[1]

    def start(self) -> None:
        if not self.config.enabled:
            return
        interface = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                # A website can't talk to this server: browsers send its own name
                # as Host, which is how DNS rebinding attacks get caught.
                allowed = {f"127.0.0.1:{interface.port}", f"localhost:{interface.port}"}
                if self.headers.get("Host") not in allowed:
                    self.send_error(403)
                    return
                # A page on another site can still reach this address, but browsers
                # mark what it sends, so it can't show or hide her.
                if self.headers.get("Sec-Fetch-Site", "none") not in ("none", "same-origin"):
                    self.send_error(403)
                    return
                path = self.path.split("?")[0]
                # Only these paths exist, so nothing else in the project can be read.
                if path in PAGES:
                    self.send_page(PAGES[path])
                elif path == "/icon.png" and ICON_FILE.exists():
                    self.send_page(ICON_FILE, "image/png")
                elif path == "/events":
                    self.send_events()
                elif path == "/hide":
                    interface.hide()
                    self.send_response(204)
                    self.end_headers()
                elif path == "/show":
                    interface.show()
                    self.send_response(204)
                    self.end_headers()
                else:
                    self.send_error(404)

            def send_page(self, page, kind="text/html; charset=utf-8"):
                body = page.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def send_events(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                events = interface.subscribe()
                try:
                    while True:
                        try:
                            event = events.get(timeout=HEARTBEAT_SECONDS)
                        except queue.Empty:
                            self.wfile.write(b": still here\n\n")
                            self.wfile.flush()
                            continue
                        if event is None:
                            return
                        self.wfile.write(f"data: {json.dumps(event)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                except OSError:
                    pass  # the window was closed
                finally:
                    interface.unsubscribe(events)

            def log_message(self, *args):
                pass

        self.server = SingleInstanceServer(("127.0.0.1", self.config.port), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        if self.config.open_window:
            self.open_window()

    def open_window(self) -> None:
        # After a hard crash her old window is still there, and it reconnects by itself.
        if find_window():
            self.kept_window = True
            return
        url =f"http://127.0.0.1:{self.port}/{self.config.style}.html?live=1"
        browser = chrome_path() or next((path for path in EDGE_PATHS if Path(path).exists()), None)
        if browser is None:
            webbrowser.open(url)
            return
        # --app gives a plain window with no tabs or address bar, and its own
        # profile keeps it apart from Jean's normal browsing.
        size = (
            ["--start-fullscreen"] if self.config.fullscreen
            else [f"--window-size={self.config.width},{self.config.height}"]
        )
        self.window = subprocess.Popen([
            browser,
            f"--app={url}",
            *size,
            f"--user-data-dir={WINDOW_PROFILE}",
            "--no-first-run",
            "--no-default-browser-check",
        ])

    def hide(self) -> None:
        hide_window()
        if self.current_state != "idle":
            self.corner.show()  # she stepped aside in the middle of talking to him

    def show(self) -> None:
        self.open_window()  # after a game she comes back with no window
        show_window()
        self.corner.hide()

    def sleep(self) -> None:
        """Her window goes completely, taskbar included, but she keeps running and listening.

        Minimizing would leave her in the taskbar. "Reviens" or starting her opens it again.
        """
        close_own_window()
        self.window = None
        self.kept_window = False
        if self.current_state != "idle":
            self.corner.show()  # she still has to say goodbye

    def called(self) -> None:
        """He can see she heard him from any app. Her big sphere already shows it."""
        if not is_in_front():
            self.corner.show()

    def stop(self) -> None:
        self.corner.stop()
        with self.lock:
            for client in self.clients:
                client.put(None)
        if self.window:
            self.window.terminate()
        elif self.kept_window:
            close_own_window()  # she didn't open it, but it mustn't stay over a game
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def subscribe(self) -> queue.Queue:
        events: queue.Queue = queue.Queue()
        events.put({
            "kind": "hello",
            "state": self.current_state,
            "hue": self.config.orb_hue,
            "speed": self.config.orb_speed,
            "captions": self.config.captions,
        })
        with self.lock:
            self.clients.append(events)
        return events

    def unsubscribe(self, events: queue.Queue) -> None:
        with self.lock:
            if events in self.clients:
                self.clients.remove(events)

    def publish(self, kind: str, **data) -> None:
        with self.lock:
            for client in self.clients:
                client.put({"kind": kind, **data})

    def state(self, name: str) -> None:
        self.corner.state = name
        if name != self.current_state:
            self.current_state = name
            self.publish("state", state=name)

    def level(self, value: float) -> None:
        self.corner.level = value
        now = time.monotonic()
        if now - self.last_level >= MIN_LEVEL_SECONDS:
            self.last_level = now
            self.publish("level", level=round(value, 3))

    def heard(self, text: str) -> None:
        if self.config.captions:
            self.publish("heard", text=text)

    def reply(self, text: str) -> None:
        if self.config.captions:
            self.publish("reply", text=text)

    def needs_ok(self, text: str) -> None:
        # Not a caption: with captions off, this is still how he sees what he's approving.
        self.publish("ok", text=text)
