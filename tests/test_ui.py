import http.client
import json
from pathlib import Path

import numpy as np
import pytest

from orion.config import UIConfig, load_config
from orion.ui import HUD_FILE, ORB_FILE, Interface, audio_level


@pytest.fixture
def ui():
    interface = Interface(UIConfig(port=0, open_window=False, orb_hue=120, orb_speed=0.5))
    interface.start()
    yield interface
    interface.stop()


def get(ui, path, host=None, fetch_site=None):
    connection = http.client.HTTPConnection("127.0.0.1", ui.port, timeout=5)
    connection.putrequest("GET", path, skip_host=True)
    connection.putheader("Host", host or f"127.0.0.1:{ui.port}")
    if fetch_site:
        connection.putheader("Sec-Fetch-Site", fetch_site)
    connection.endheaders()
    return connection.getresponse()


def next_event(response):
    while True:
        line = response.readline().decode("utf-8").strip()
        if line.startswith("data: "):
            return json.loads(line[6:])


def test_the_orb_page_is_served(ui):
    response = get(ui, "/orb.html?live=1")
    assert response.status == 200 and b"<title>Evie</title>" in response.read()


@pytest.mark.parametrize("path", [
    "/", "/config.yaml", "/memory.sqlite", "/../config.yaml", "/ui/orb.html", "/voices.html",
    "/orb.html/../../config.yaml",
])
def test_nothing_else_can_be_read(ui, path):
    assert get(ui, path).status == 404


def test_other_websites_are_refused(ui):
    assert get(ui, "/orb.html", host="evil.example").status == 403
    assert get(ui, "/events", host="evil.example").status == 403


@pytest.mark.parametrize("path", ["/show", "/hide", "/events", "/orb.html"])
@pytest.mark.parametrize("site", ["cross-site", "same-site"])
def test_a_page_on_another_site_cannot_reach_her(ui, monkeypatch, path, site):
    calls = []
    monkeypatch.setattr(ui, "show", lambda: calls.append("show"))
    monkeypatch.setattr(ui, "hide", lambda: calls.append("hide"))
    assert get(ui, path, fetch_site=site).status == 403 and calls == []


def test_her_own_page_still_works(ui, monkeypatch):
    calls = []
    monkeypatch.setattr(ui, "hide", lambda: calls.append(True))
    assert get(ui, "/orb.html", fetch_site="none").status == 200
    assert get(ui, "/hide", fetch_site="same-origin").status == 204 and calls == [True]


def test_a_second_evie_cannot_start(ui):
    second = Interface(UIConfig(port=ui.port, open_window=False))
    with pytest.raises(OSError):
        second.start()


def test_it_only_listens_on_this_computer(ui):
    assert ui.server.server_address[0] == "127.0.0.1"


def test_a_new_window_gets_the_settings_and_state(ui):
    ui.state("thinking")
    hello = {"kind": "hello", "state": "thinking", "hue": 120, "speed": 0.5, "captions": True}
    assert next_event(get(ui, "/events")) == hello


def test_events_reach_the_window(ui):
    events = get(ui, "/events")
    next_event(events)
    ui.state("speaking")
    ui.heard("salut")
    ui.reply("bonjour")
    ui.needs_ok("Get-Date")
    assert next_event(events) == {"kind": "state", "state": "speaking"}
    assert next_event(events) == {"kind": "heard", "text": "salut"}
    assert next_event(events) == {"kind": "reply", "text": "bonjour"}
    assert next_event(events) == {"kind": "ok", "text": "Get-Date"}


def test_repeated_states_are_not_resent(ui):
    events = get(ui, "/events")
    next_event(events)
    ui.state("idle")
    ui.state("idle")
    ui.state("listening")
    assert next_event(events) == {"kind": "state", "state": "listening"}


def test_levels_are_rate_limited(ui):
    queue = ui.subscribe()
    queue.get()
    for _ in range(100):
        ui.level(0.5)
    assert queue.qsize() <= 2


def test_a_disabled_interface_starts_nothing():
    interface = Interface(UIConfig(enabled=False))
    interface.start()
    interface.state("thinking")
    interface.heard("x")
    interface.stop()
    assert interface.server is None


def test_audio_level_range():
    assert audio_level(np.zeros(10, dtype=np.float32)) == 0
    assert audio_level(np.zeros(0, dtype=np.float32)) == 0
    assert audio_level(np.ones(10, dtype=np.float32)) == 1
    assert 0 < audio_level(np.full(10, 0.05, dtype=np.float32)) < 1


@pytest.mark.parametrize("page", [ORB_FILE, HUD_FILE])
def test_the_page_never_treats_text_as_html(page):
    source = page.read_text(encoding="utf-8")
    assert "innerHTML" not in source and "insertAdjacentHTML" not in source
    assert "textContent" in source


def test_the_hud_is_served(ui):
    response = get(ui, "/hud.html?live=1")
    assert response.status == 200 and b'id="hud"' in response.read()


def test_esc_on_the_hud_hides_her(ui, monkeypatch):
    calls = []
    monkeypatch.setattr(ui, "hide", lambda: calls.append(True))
    assert get(ui, "/hide").status == 204 and calls == [True]


@pytest.mark.parametrize("page", [ORB_FILE, HUD_FILE])
def test_the_way_out_is_on_the_page(page):
    assert 'fetch("/hide")' in page.read_text(encoding="utf-8")


def test_her_icon_is_served_as_an_image(ui, tmp_path, monkeypatch):
    icon = tmp_path / "evie.png"
    icon.write_bytes(b"\x89PNG")
    monkeypatch.setattr("orion.ui.ICON_FILE", icon)
    response = get(ui, "/icon.png")
    assert response.status == 200 and response.getheader("Content-Type") == "image/png"


def test_the_sphere_is_the_default_design():
    assert UIConfig().style == "orb" and load_config().ui.style == "orb"


def test_the_launcher_starts_hands_free():
    assert "-m orion --listen" in (Path(ORB_FILE).parent.parent / "Evie.bat").read_text()


def test_the_launcher_leaves_no_console_to_close_or_wait_on():
    launcher = (Path(ORB_FILE).parent.parent / "Evie.bat").read_text()
    assert "pythonw.exe -m orion.start" in launcher and "pause" not in launcher


def test_with_captions_off_only_the_approval_box_shows_text():
    interface = Interface(UIConfig(port=0, open_window=False, captions=False))
    interface.start()
    try:
        events = get(interface, "/events")
        assert next_event(events)["captions"] is False
        interface.heard("what time is it?")
        interface.reply("It's noon.")
        interface.needs_ok("Close Discord")
        assert next_event(events) == {"kind": "ok", "text": "Close Discord"}
    finally:
        interface.stop()


def test_her_settings_turn_the_captions_off():
    assert load_config().ui.captions is False


def test_a_new_start_keeps_a_window_left_by_a_crash(monkeypatch):
    opened = []
    monkeypatch.setattr("orion.ui.find_window", lambda: 123)
    monkeypatch.setattr("orion.ui.subprocess.Popen", opened.append)
    Interface(UIConfig(port=0)).open_window()
    assert opened == []


def test_a_window_left_by_a_crash_closes_with_her(monkeypatch):
    closed = []
    monkeypatch.setattr("orion.ui.find_window", lambda: 123)
    monkeypatch.setattr("orion.ui.close_own_window", lambda: closed.append(True))
    interface = Interface(UIConfig(port=0))
    interface.open_window()
    interface.stop()
    assert closed == [True]


def test_a_test_interface_never_closes_the_real_window(ui, monkeypatch):
    closed = []
    monkeypatch.setattr("orion.ui.close_own_window", lambda: closed.append(True))
    ui.stop()
    assert closed == []


def test_sleeping_closes_her_window_so_the_taskbar_empties(ui, monkeypatch):
    closed = []
    monkeypatch.setattr("orion.ui.close_own_window", lambda: closed.append(True))
    ui.kept_window = True
    ui.sleep()
    assert closed == [True] and ui.window is None and ui.kept_window is False


def test_she_keeps_listening_while_asleep(ui, monkeypatch):
    monkeypatch.setattr("orion.ui.close_own_window", lambda: None)
    ui.sleep()
    assert ui.server is not None and get(ui, "/orb.html").status == 200


def test_the_corner_sphere_stays_for_her_goodbye(ui, monkeypatch):
    calls = []
    monkeypatch.setattr("orion.ui.close_own_window", lambda: None)
    monkeypatch.setattr(ui.corner, "show", lambda: calls.append(True))
    ui.state("thinking")
    ui.sleep()
    assert calls == [True]


def test_she_can_be_woken_with_her_window_after_sleeping(ui, monkeypatch):
    opened = []
    monkeypatch.setattr("orion.ui.close_own_window", lambda: None)
    monkeypatch.setattr("orion.ui.find_window", lambda: None)
    monkeypatch.setattr("orion.ui.show_window", lambda: None)
    monkeypatch.setattr("orion.ui.subprocess.Popen", opened.append)
    ui.sleep()
    ui.show()
    assert len(opened) == 1


def test_she_can_be_called_back_after_a_game_with_no_window(ui, monkeypatch):
    opened = []
    monkeypatch.setattr("orion.ui.find_window", lambda: None)
    monkeypatch.setattr("orion.ui.show_window", lambda: None)
    monkeypatch.setattr("orion.ui.subprocess.Popen", opened.append)
    ui.show()
    assert len(opened) == 1
