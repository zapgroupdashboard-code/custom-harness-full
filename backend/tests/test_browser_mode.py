"""Headless or full browser: the setting, and who may watch the full one."""

from __future__ import annotations

import socket
import threading
from types import SimpleNamespace as Obj

import pytest
from starlette.websockets import WebSocketDisconnect

from backend import runtime
from backend.harness.sandbox import Sandbox
from backend.tests.test_isolation import _login, client  # noqa: F401

ORIGIN = {"Origin": "http://localhost:5173"}


def test_mode_setting(client) -> None:  # noqa: F811
    _login(client, "alice")
    settings = client.get("/api/settings").json()
    assert settings["browser_mode"] == "headless"
    base = {"model": settings["model"], "step_budget": 25}
    saved = client.put("/api/settings", json={**base, "browser_mode": "full"})
    assert saved.json()["browser_mode"] == "full"
    # Left out, the saved mode stays.
    assert client.put("/api/settings", json=base).json()["browser_mode"] == "full"
    assert client.put("/api/settings", json={**base, "browser_mode": "x"}).status_code == 422


def _container(*commands: str):
    return Obj(
        top=lambda: {"Processes": [["1", command] for command in commands]},
        reload=lambda: None,
        ports={"5900/tcp": [{"HostIp": "127.0.0.1", "HostPort": "50123"}]},
    )


def test_only_the_full_browser_can_be_watched() -> None:
    sandbox = Sandbox()
    assert sandbox.vnc_address() is None
    sandbox._container = _container("/x/chrome-headless-shell --remote-debugging-port=9222")
    assert sandbox.vnc_address() is None
    sandbox._container = _container("/x/chrome --remote-debugging-port=9222")
    assert sandbox.vnc_address() == ("127.0.0.1", 50123)


@pytest.fixture()
def screen():
    """A server that sends back what it gets, in place of the VNC server."""
    server = socket.create_server(("127.0.0.1", 0))

    def serve() -> None:
        try:
            connection, _ = server.accept()
        except OSError:
            return
        with connection:
            while data := connection.recv(1024):
                connection.sendall(data)

    threading.Thread(target=serve, daemon=True).start()
    yield server.getsockname()
    server.close()


def test_live_view_is_private(client, screen, monkeypatch) -> None:  # noqa: F811
    _login(client, "alice")
    chat = client.post("/api/conversations", json={}, headers=ORIGIN).json()["id"]
    path = f"/api/conversations/{chat}/browser"
    assert client.get(path).json() == {"live": False, "password": ""}

    sandbox = Obj(vnc_address=lambda: screen, vnc_password="secret")
    live = Obj(sandbox=sandbox, request_cancel=lambda: None, stop_sandbox=lambda: None)
    monkeypatch.setitem(runtime._sessions, chat, live)
    assert client.get(path).json() == {"live": True, "password": "secret"}

    def refused(headers: dict) -> None:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"{path}/screen", headers=headers):
                pass

    refused({"Origin": "https://evil.example"})
    refused({})
    with client.websocket_connect(f"{path}/screen", headers=ORIGIN) as page:
        page.send_bytes(b"hello")
        assert page.receive_bytes() == b"hello"

    client.post("/api/auth/logout", headers=ORIGIN)
    refused(ORIGIN)
    _login(client, "bob")
    refused(ORIGIN)
    assert client.get(path).status_code == 404
