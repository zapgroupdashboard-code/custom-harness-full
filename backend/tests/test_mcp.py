"""MCP servers: what users may add, what the page can see, and the agent's side."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend import runtime
from backend.harness import mcp_client
from backend.harness.core.session import AgentSession
from backend.harness.mcp_client import McpServer, UserMcpTools, check_server, tool_name
from backend.tests.test_isolation import _login, client  # noqa: F401  (fixture)

NEW = {"name": "docs", "kind": "url", "target": "https://x.test/mcp", "secrets": {"X-Key": "s3cret"}}


@pytest.fixture()
def calls(monkeypatch: pytest.MonkeyPatch) -> list:
    """Record connects and disconnects instead of doing them."""
    log: list = []
    monkeypatch.setattr(mcp_client, "connect", lambda server: log.append(("on", server.name)))
    monkeypatch.setattr(mcp_client, "disconnect", lambda server_id: log.append(("off", server_id)))
    return log


def test_add_toggle_remove(client, calls) -> None:  # noqa: F811
    _login(client, "alice")
    added = client.post("/api/mcp", json=NEW)
    assert added.status_code == 200, added.text
    server_id = added.json()["id"]
    assert client.post("/api/mcp", json=NEW).status_code == 409

    listed = client.get("/api/mcp")
    assert "s3cret" not in added.text + listed.text
    assert listed.json()[0]["secret_names"] == ["X-Key"]

    off = client.patch(f"/api/mcp/{server_id}", json={"enabled": False}).json()
    assert (off["enabled"], off["status"]) == (False, "off")
    assert client.patch(f"/api/mcp/{server_id}", json={"enabled": True}).json()["enabled"]
    assert client.delete(f"/api/mcp/{server_id}").status_code == 200
    assert client.get("/api/mcp").json() == []
    assert calls == [("on", "docs"), ("off", server_id), ("on", "docs"), ("off", server_id)]


def test_servers_are_private(client, calls) -> None:  # noqa: F811
    assert client.get("/api/mcp").status_code == 401
    _login(client, "alice")
    server_id = client.post("/api/mcp", json=NEW).json()["id"]
    _login(client, "bob")
    assert client.get("/api/mcp").json() == []
    assert client.patch(f"/api/mcp/{server_id}", json={"enabled": False}).status_code == 404
    assert client.delete(f"/api/mcp/{server_id}").status_code == 404
    assert client.post("/api/mcp", json=NEW).status_code == 200  # same name, other user


@pytest.mark.parametrize(
    "server",
    [
        ("bad name", "url", "https://x.test", {}),
        ("a", "url", "file:///etc/passwd", {}),
        ("a", "url", "https://", {}),
        ("a", "url", "https://x.test", {"X-A": "1\r\nX-B: 2"}),
        ("a", "url", "https://x.test", {"X A": "1"}),
        ("a", "command", "  ", {}),
        ("a", "command", "npx 'oops", {}),
        ("a", "command", "npx x", {"A-B": "1"}),
        ("a", "command", "npx x", {"A": "1\nB=2"}),
        ("a", "other", "x", {}),
    ],
)
def test_bad_servers_are_refused(server) -> None:
    assert check_server(*server)


def test_tool_names_are_valid_and_unique() -> None:
    assert tool_name("docs", "read_file") == "mcp__docs__read_file"
    odd = [tool_name("a", "x.y"), tool_name("a", "x/y"), tool_name("a", "z" * 90), tool_name("a", "z" * 91)]
    assert len(set(odd)) == 4
    assert all(len(name) <= 64 and "." not in name and "/" not in name for name in odd)


def fake_tools(monkeypatch, enabled: list[McpServer]) -> UserMcpTools:
    tool = SimpleNamespace(name="echo", description="Echo", input_schema={"type": "object"})
    monkeypatch.setattr(
        mcp_client,
        "connect",
        lambda server: SimpleNamespace(
            server=server, status="connected", tools=[tool], settled=SimpleNamespace(wait=lambda t: None)
        ),
    )
    monkeypatch.setattr(mcp_client, "_call", lambda server, name, arguments: f"{name} {arguments}")
    return UserMcpTools(1, lambda: enabled)


def test_agent_gets_the_tools_until_the_server_is_off(monkeypatch) -> None:
    enabled = [McpServer(1, 1, "docs", "url", "https://x.test", {})]
    tools = fake_tools(monkeypatch, enabled)
    session = AgentSession(None, None, mcp=tools)
    assert tools.prepare() == ""
    assert "mcp__docs__echo" in [s["function"]["name"] for s in session._tool_schemas()]
    assert session._dispatch("mcp__docs__echo", {"a": 1}) == "echo {'a': 1}"

    enabled.clear()  # turned off in the middle of a reply
    assert "turned off" in session._dispatch("mcp__docs__echo", {})
    tools.prepare()
    assert tools.schemas == []


def test_connections_close_with_the_page(monkeypatch) -> None:
    for name in ("_locks", "_owners", "_last_presence"):
        monkeypatch.setattr(runtime, name, {})
    closed: list[int] = []
    monkeypatch.setattr(mcp_client, "connected_users", lambda: {1: 1000.0, 2: 1000.0})
    monkeypatch.setattr(mcp_client, "disconnect_user", closed.append)
    runtime._last_presence.update({1: 1000.0, 2: 0})
    runtime._close_unused_mcp(1001.0)
    assert closed == [2]
