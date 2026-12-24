"""/compact in the web chat compacts the history instead of reaching the agent."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from backend import runtime
from backend.harness.context import compactor
from backend.harness.core.session import AgentSession
from backend.harness.db import repo
from backend.tests.test_isolation import _login, client  # noqa: F401  (fixture)


class FakeModel:
    """Stands in for OpenRouter and counts the calls."""

    def __init__(self, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self.error = error
        self.chat = self

    def send(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        message = SimpleNamespace(content="the summary")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)], usage=None)


def _compact(client, monkeypatch, turns: int, model: FakeModel, text="/compact"):  # noqa: F811
    monkeypatch.setattr(compactor, "_offload", lambda *a: None)
    for name in ("_sessions", "_locks", "_last_used", "_owners", "_last_presence"):
        monkeypatch.setattr(runtime, name, {})
    _login(client, "alice")
    chat = client.post("/api/conversations", json={}).json()["id"]
    history = []
    for i in range(turns):
        history.append({"role": "user", "content": f"question {i} " + "x" * 4000})
        history.append({"role": "assistant", "content": f"answer {i}"})
    repo.replace_messages(chat, history)
    runtime._sessions[chat] = AgentSession(None, model, history, conversation_id=chat)
    response = client.post(f"/api/conversations/{chat}/messages", json={"content": text})
    assert response.status_code == 200, response.text
    events = [
        json.loads(line.removeprefix("data: "))
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    return chat, history, events


@pytest.mark.parametrize("text", ["/compact", " /compact \n"])
def test_compact_saves_the_summary_and_reports_it(client, monkeypatch, text) -> None:  # noqa: F811
    model = FakeModel()
    chat, history, events = _compact(client, monkeypatch, 5, model, text)

    assert [e["type"] for e in events] == ["notice", "turn_finished"]
    assert events[0]["message"].startswith("Context compacted: about ")
    assert len(model.calls) == 1  # only the summary; the agent did not run

    stored = repo.load_messages(chat)
    assert stored[0]["role"] == "system"
    assert "the summary" in stored[0]["content"]
    assert stored[1:] == history[-6:]
    assert not runtime.is_running(chat)
    assert client.get(f"/api/conversations/{chat}").json()["title"] == "New chat"


def test_short_chat_is_left_alone(client, monkeypatch) -> None:  # noqa: F811
    model = FakeModel()
    chat, history, events = _compact(client, monkeypatch, 3, model)
    assert [e["type"] for e in events] == ["notice", "turn_finished"]
    assert events[0]["message"].startswith("Compaction skipped")
    assert model.calls == []
    assert repo.load_messages(chat) == history


def test_failed_compact_keeps_the_history(client, monkeypatch) -> None:  # noqa: F811
    chat, history, events = _compact(client, monkeypatch, 5, FakeModel(RuntimeError("no network")))
    assert events[0] == {"type": "error", "message": "no network"}
    assert repo.load_messages(chat) == history
    assert not runtime.is_running(chat)
