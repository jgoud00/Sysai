import socket
import sys
import threading
import time
from pathlib import Path
from unittest.mock import Mock
from urllib.request import urlopen

import pytest
import uvicorn
import yaml

from app import sysai_tui
from app.sysai_tui import API, PANELS, Operator
from cockpit.mock_server import app, specification

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def url():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="error", ws="none"))
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        thread.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(0.01)
            assert server.started
            yield f"http://127.0.0.1:{sock.getsockname()[1]}"
        finally:
            server.should_exit = True
            thread.join(timeout=5)


@pytest.fixture
def ui(url):
    operator = Operator(API(url))
    operator.refresh()
    return operator


def screen(ui):
    return "\n".join(text for text, _ in ui.rows(79, 24))


def ask(ui, text):
    for key in "/" + text + "\n":
        ui.key(key)
    return screen(ui)


def test_panels_and_read_only(ui):
    page = screen(ui)
    for label in (
        *PANELS,
        "sysaid ok",
        "sysai-watchd up",
        "CPU",
        "RAM",
        "Disk",
        "Load",
        "demo.service",
        "Tab",
    ):
        assert label in page
    ui.key("\t")
    assert "> Safety gate" in screen(ui)
    page = ask(ui, "disk usage")
    for label in ("READ_ONLY", "df -h", "human-readable sizes", "NONE", "[Enter] Run"):
        assert label in page
    ui.key("\n")
    assert "/dev/vda1" in screen(ui)
    assert ui.key("q")


def test_cli_loop(url, monkeypatch):
    terminal = Mock()
    terminal.getmaxyx.return_value = (24, 80)
    terminal.get_wch.side_effect = iter("/disk\n\nq")
    monkeypatch.setattr(sys, "argv", ["sysai-tui", "--api-url", url])
    monkeypatch.setattr(sysai_tui.curses, "wrapper", lambda run, ui: run(terminal, ui))
    monkeypatch.setattr(sysai_tui.curses, "has_colors", lambda: False)
    monkeypatch.setattr(sysai_tui.curses, "curs_set", lambda _: None)
    sysai_tui.main()
    rendered = [call.args[2] for call in terminal.addnstr.call_args_list]
    assert any("/dev/vda1" in line for line in rendered)
    assert terminal.timeout.call_args_list[0].args[0] >= 2000


def test_approve_and_undo(ui):
    page = ask(ui, "create directory")
    for label in ("MUTATING", "mkdir demo", "rmdir demo", "[A] Approve", "[R] Reject"):
        assert label in page
    ui.rows(18, 4)
    ui.key("a")
    assert ui.modal
    screen(ui)
    ui.key("A")
    assert ui.latest()["id"] == ui.proposal["id"]
    page = screen(ui)
    assert "/etc@" in page and "systemd@" in page
    ui.key("u")
    assert "rolled_back" in screen(ui)
    assert ui.api("snapshots")[0]["restored"]


def test_reject(ui):
    before = ui.api("snapshots")
    ask(ui, "restart service")
    ui.key("R")
    ui.key("A")
    assert "rejected" in screen(ui)
    assert ui.api("snapshots") == before


def test_guard_overrides_model(ui):
    page = ask(ui, "delete filesystem")
    assert "DESTRUCTIVE BLOCKED" in page and "Approve" not in page
    assert ui.proposal["response"]["risk_level"] == "READ_ONLY"
    for key in ("A", "\n"):
        ui.key(key)
    assert not ui.pending and not ui.message
    assert any("BLOCKED" in line and color == 3 for line, color in ui.rows(79, 24))


def test_reconnect(url):
    with socket.socket() as closed:
        closed.bind(("127.0.0.1", 0))
        ui = Operator(API(f"http://127.0.0.1:{closed.getsockname()[1]}"))
        ui.refresh()
        assert "OFFLINE" in screen(ui)
    ui.api = API(url)
    ui.key("r")
    assert "sysaid ok" in screen(ui)


def test_static_and_contract(url):
    with urlopen(url + "/", timeout=3) as response:
        assert response.headers.get_content_type() == "text/html"
        html = response.read()
    assert html == (ROOT / "cockpit/static/index.html").read_bytes().replace(
        b"\r\n", b"\n"
    )
    assert len(html) < 40000
    for link in (b"http://", b"https://", b"src=", b"@import"):
        assert link not in html.lower()
    spec = yaml.safe_load((ROOT / "cockpit/openapi.yaml").read_text())
    assert spec == specification()
    assert "text/html" in spec["paths"]["/"]["get"]["responses"]["200"]["content"]
    assert "/api/snapshots" in spec["paths"]
