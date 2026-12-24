"""/clear empties one chat: its messages, tool runs and the agent's memory of it."""

from __future__ import annotations

import asyncio

import pytest

from backend import runtime
from backend.harness.db import repo
from backend.tests.test_isolation import _login, client  # noqa: F401  (fixture)


class FakeSession:
    def __init__(self) -> None:
        self.stopped = False

    def request_cancel(self) -> None:
        pass

    def stop_sandbox(self) -> None:
        self.stopped = True


@pytest.fixture()
def chat(client, monkeypatch):  # noqa: F811
    for name in ("_sessions", "_locks", "_last_used", "_owners", "_last_presence"):
        monkeypatch.setattr(runtime, name, {})
    _login(client, "alice")
    return _new_chat(client)


def _new_chat(client) -> str:  # noqa: F811
    chat = client.post("/api/conversations", json={}).json()["id"]
    repo.set_title_if_default(chat, "draw a cat")
    repo.replace_messages(
        chat, [{"role": "user", "content": "draw a cat"}, {"role": "assistant", "content": "ok"}]
    )
    repo.record_tool_run(chat, "1", "bash", {}, "out", 5)
    return chat


def _get(client, chat) -> dict:  # noqa: F811
    return client.get(f"/api/conversations/{chat}").json()


def test_clear_empties_only_this_chat(client, chat) -> None:  # noqa: F811
    other = _new_chat(client)
    live = runtime._sessions[chat] = FakeSession()
    assert _get(client, other)["title"] == "draw a cat"
    assert client.post(f"/api/conversations/{chat}/clear").json() == {"ok": True}

    detail = _get(client, chat)
    assert (detail["messages"], detail["tool_runs"]) == ([], [])
    assert (detail["title"], detail["status"]) == ("New chat", "active")
    assert live.stopped and runtime.peek_live_session(chat) is None
    assert repo.load_messages(chat) == []
    assert len(_get(client, other)["messages"]) == 2
    assert len(_get(client, other)["tool_runs"]) == 1


def test_a_typed_title_stays(client, chat) -> None:  # noqa: F811
    client.patch(f"/api/conversations/{chat}", json={"title": "My cats"})
    client.post(f"/api/conversations/{chat}/clear")
    assert _get(client, chat)["title"] == "My cats"


def test_not_while_the_agent_works(client, chat) -> None:  # noqa: F811
    asyncio.run(runtime.conversation_lock(chat).acquire())
    assert client.post(f"/api/conversations/{chat}/clear").status_code == 409
    assert len(repo.load_messages(chat)) == 2


def test_not_someone_elses_chat(client, chat) -> None:  # noqa: F811
    client.post("/api/auth/logout")
    assert client.post(f"/api/conversations/{chat}/clear").status_code == 401
    _login(client, "bob")
    assert client.post(f"/api/conversations/{chat}/clear").status_code == 404
    assert len(repo.load_messages(chat)) == 2
