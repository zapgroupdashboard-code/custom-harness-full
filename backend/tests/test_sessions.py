"""Turns outlive the page, and unused sessions are closed."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from backend import runtime, turns
from backend.harness.config import SANDBOX_IDLE_TIMEOUT_SEC, UI_CLOSED_TIMEOUT_SEC
from backend.harness.core.events import Event
from backend.harness.db import repo
from backend.tests.test_isolation import _login, client  # noqa: F401  (fixture)


class FakeSession:
    def __init__(self) -> None:
        self.stopped = False
        self.go_on = threading.Event()
        self.threads: set[int] = set()

    def send(self, content: str):
        for event in (
            Event(type="turn_started"),
            Event(type="assistant_message", content="done"),
            Event(type="turn_finished", steps_used=0),
        ):
            self.threads.add(threading.get_ident())
            yield event
            self.go_on.wait(5)

    def persistable_messages(self) -> list[dict]:
        return [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "done"}]

    def context_usage(self) -> tuple[int, bool]:
        return 0, True

    def request_cancel(self) -> None:
        self.go_on.set()

    def stop_sandbox(self) -> None:
        self.stopped = True


@pytest.fixture()
def session(monkeypatch: pytest.MonkeyPatch) -> FakeSession:
    for name in ("_sessions", "_locks", "_last_used", "_owners", "_last_presence"):
        monkeypatch.setattr(runtime, name, {})
    live = FakeSession()
    runtime._sessions["chat"] = live
    runtime._owners["chat"] = 1
    runtime.mark_used("chat")
    runtime.note_presence(1)
    return live


def close() -> list[str]:
    return asyncio.run(runtime.close_unused_sessions())


def test_open_page_keeps_the_session(session: FakeSession) -> None:
    assert close() == []
    assert not session.stopped


def test_closed_page_closes_the_session(session: FakeSession) -> None:
    runtime._last_presence[1] -= UI_CLOSED_TIMEOUT_SEC
    runtime.note_presence(2)  # someone else's page does not count
    assert close() == ["chat"]
    assert session.stopped
    assert runtime.peek_live_session("chat") is None


def test_idle_chat_is_closed_with_the_page_open(session: FakeSession) -> None:
    runtime._last_used["chat"] -= SANDBOX_IDLE_TIMEOUT_SEC
    assert close() == ["chat"]


def test_working_agent_is_never_interrupted(session: FakeSession) -> None:
    runtime._last_presence[1] = 0
    runtime._last_used["chat"] = 0

    async def check() -> None:
        async with runtime.conversation_lock("chat"):
            assert await runtime.close_unused_sessions() == []
        assert await runtime.close_unused_sessions() == ["chat"]

    asyncio.run(check())


def test_turn_is_saved_when_nobody_listens(
    session: FakeSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    saved: list[str] = []
    monkeypatch.setattr(repo, "set_title_if_default", lambda *a: None)
    monkeypatch.setattr(repo, "replace_messages", lambda chat, messages: saved.append(chat))
    monkeypatch.setattr(turns, "get_live_session", lambda chat, user: session)

    async def check() -> None:
        await turns.start_turn("chat", 1, "hi")  # the queue is never read
        assert runtime.is_running("chat")
        session.go_on.set()
        while runtime.is_running("chat"):
            await asyncio.sleep(0.01)

    asyncio.run(asyncio.wait_for(check(), 5))
    assert saved == ["chat"]
    assert len(session.threads) == 1


def test_running_chat_over_http(client, session, monkeypatch) -> None:  # noqa: F811
    _login(client, "alice")
    chat = client.post("/api/conversations", json={}).json()["id"]
    runtime._sessions[chat] = session
    asyncio.run(runtime.conversation_lock(chat).acquire())

    detail = client.get(f"/api/conversations/{chat}").json()
    assert detail["running"] is True
    assert [m["content"] for m in detail["messages"]] == ["hi", "done"]
    second = client.post(f"/api/conversations/{chat}/messages", json={"content": "x"})
    assert second.status_code == 409
    assert client.post(f"/api/conversations/{chat}/end").status_code == 409


def test_presence_needs_sign_in_and_does_not_extend_it(client, monkeypatch) -> None:  # noqa: F811
    assert client.post("/api/presence").status_code == 401
    _login(client, "alice")
    touched: list[str] = []
    monkeypatch.setattr(repo, "touch_auth_session", touched.append)
    monkeypatch.setattr("backend.auth._as_utc", _minutes_ago(monkeypatch))
    before = time.time()
    assert client.post("/api/presence").status_code == 200
    assert touched == []
    assert max(runtime._last_presence.values()) >= before
    client.get("/api/conversations")
    assert len(touched) == 1


def _minutes_ago(monkeypatch):
    """Make last_seen_at look 5 minutes old without failing the other checks."""
    from datetime import timedelta

    from backend import auth

    original = auth._as_utc
    return lambda value: original(value) - timedelta(minutes=5)
