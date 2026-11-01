import subprocess
import sys

import pytest

from orion.config import PROJECT_ROOT, UIConfig, load_config
from orion.start import DEFAULT_PORT, LAUNCHER, main, read_port, show_running
from orion.ui import Interface


@pytest.fixture
def ui():
    interface = Interface(UIConfig(port=0, open_window=False))
    interface.start()
    yield interface
    interface.stop()


@pytest.fixture
def opened(monkeypatch):
    calls = []
    monkeypatch.setattr("orion.start.subprocess.Popen", lambda *args, **kwargs: calls.append((args, kwargs)))
    return calls


def test_a_running_evie_shows_herself(ui, monkeypatch):
    calls = []
    monkeypatch.setattr(ui, "show", lambda: calls.append(True))
    assert show_running(ui.port) is True
    assert calls == [True]


def test_nothing_shows_if_she_just_closed():
    interface = Interface(UIConfig(port=0, open_window=False))
    interface.start()
    port = interface.port
    interface.stop()
    assert show_running(port) is False


def test_she_starts_with_no_console_when_she_isnt_running(monkeypatch, opened):
    monkeypatch.setattr("orion.start.show_running", lambda port: False)
    main()
    assert opened == [((["cmd", "/c", str(LAUNCHER), "hidden"],), {"creationflags": subprocess.CREATE_NO_WINDOW})]


def test_she_isnt_started_twice(monkeypatch, opened):
    monkeypatch.setattr("orion.start.show_running", lambda port: True)
    main()
    assert opened == []


def test_the_port_comes_from_her_settings():
    assert read_port() == load_config().ui.port
    assert DEFAULT_PORT == UIConfig().port


def test_a_double_click_loads_nothing_heavy():
    code = "import orion.start, sys; print(sorted({'numpy', 'ollama', 'pydantic'} & set(sys.modules)))"
    result = subprocess.run([sys.executable, "-c", code], cwd=PROJECT_ROOT, capture_output=True, text=True)
    assert result.stdout.strip() == "[]"
