"""/ralph in the web chat restarts the agent until the goal is met."""

from __future__ import annotations

import json
from types import SimpleNamespace as Obj

import pytest

from backend import runtime, turns
from backend.harness import planing
from backend.harness.config import RALPH_MAX_CONTINUATIONS
from backend.harness.core import session as session_module
from backend.harness.core.session import AgentSession
from backend.harness.db import repo
from backend.tests.test_isolation import _login, client  # noqa: F401  (fixture)

HISTORY = [
    {"role": "user", "content": "build the thing"},
    {"role": "assistant", "content": "started"},
]


class FakeModel:
    """Answers goal checks from `checks`; agent calls get "work N" or an error."""

    def __init__(self, checks: list[str], on_work=None) -> None:
        self.checks = checks
        self.on_work = on_work
        self.work: list[list[dict]] = []
        self.goals: list[str] = []
        self.chat = self

    def send(self, **kwargs):
        if "tools" in kwargs:
            self.work.append(kwargs["messages"])
            if self.on_work:
                self.on_work(len(self.work))
            text = f"work {len(self.work)}"
        else:
            self.goals.append(kwargs["messages"][0]["content"])
            text = self.checks.pop(0) if len(self.checks) > 1 else self.checks[0]
        message = Obj(content=text, tool_calls=None)
        return Obj(choices=[Obj(message=message)], usage=None)


@pytest.fixture()
def plan(tmp_path, monkeypatch):
    monkeypatch.setattr(planing, "WORKSPACE", tmp_path)
    monkeypatch.setattr(AgentSession, "ensure_sandbox", lambda self: None)
    for name in ("_sessions", "_locks", "_last_used", "_owners", "_last_presence"):
        monkeypatch.setattr(runtime, name, {})
    path = tmp_path / "plan.md"
    path.write_text("# Plan: x\n\n## Tasks\n\n- [x] a\n", encoding="utf-8")
    return path


def _open(client, history, model):  # noqa: F811
    _login(client, "alice")
    chat = client.post("/api/conversations", json={}).json()["id"]
    repo.replace_messages(chat, history)
    runtime._sessions[chat] = AgentSession(None, model, history, conversation_id=chat)
    return chat


def _send(client, chat, text="/ralph"):  # noqa: F811
    response = client.post(f"/api/conversations/{chat}/messages", json={"content": text})
    assert response.status_code == 200, response.text
    lines = [line for line in response.text.splitlines() if line.startswith("data: ")]
    return [json.loads(line.removeprefix("data: ")) for line in lines]


def _shown(client, chat):  # noqa: F811
    detail = client.get(f"/api/conversations/{chat}").json()
    return [message["content"] for message in detail["messages"]]


def test_continues_until_done_and_keeps_the_chat(client, plan) -> None:  # noqa: F811
    model = FakeModel(["NOT_DONE: half", "NOT_DONE: almost", "DONE: all good"])
    chat = _open(client, HISTORY, model)
    events = _send(client, chat, "/ralph finish it")

    assert [e["content"] for e in events if e["type"] == "ralph_continuation"] == ["finish it"] * 2
    assert events[-2]["message"] == "[Ralph] Goal met: all good"
    assert events[-1]["type"] == "turn_finished"
    assert "build the thing" in model.goals[0]
    # Every restart begins without the older messages...
    for messages in model.work:
        assert [m["content"] for m in messages if m["role"] != "system"] == ["finish it"]
    # ...but the chat still shows all of them, also after a new session loads it.
    expected = ["build the thing", "started", "finish it", "work 1", "finish it", "work 2"]
    assert _shown(client, chat) == expected
    reloaded = AgentSession(None, model, repo.load_messages(chat))
    assert reloaded.last_substantive_input == "build the thing"
    assert reloaded.persistable_messages() == repo.load_messages(chat)
    current = reloaded.messages[reloaded._bootstrap_len :]
    assert [m["content"] for m in current] == ["finish it", "work 2"]

    # A normal message afterwards must not drop the older ones either.
    _send(client, chat, "thanks")
    assert _shown(client, chat) == [*expected, "thanks", "work 3"]


def test_goal_already_met_does_not_run_the_agent(client, plan) -> None:  # noqa: F811
    model = FakeModel(["DONE: yes"])
    chat = _open(client, HISTORY, model)
    assert _send(client, chat)[-2]["message"] == "[Ralph] Goal met: yes"
    assert model.work == []
    assert repo.load_messages(chat) == HISTORY


def test_open_plan_items_stop_at_the_cap(client, plan) -> None:  # noqa: F811
    plan.write_text("## Tasks\n- [ ] a\n", encoding="utf-8")
    model = FakeModel(["unused"])
    chat = _open(client, HISTORY, model)
    events = _send(client, chat)
    assert len(model.work) == RALPH_MAX_CONTINUATIONS
    assert "cap" in events[-2]["message"]


def test_needs_a_plan_and_a_task(client, plan) -> None:  # noqa: F811
    model = FakeModel(["unused"])
    assert "No task" in _send(client, _open(client, [], model))[-2]["message"]
    plan.unlink()
    assert "No plan.md" in _send(client, _open(client, HISTORY, model))[-2]["message"]
    assert model.work == model.goals == []


def test_stop_ends_the_loop(client, plan) -> None:  # noqa: F811
    model = FakeModel(["NOT_DONE: x"], on_work=lambda n: n == 2 and runtime.request_cancel(chat))
    chat = _open(client, HISTORY, model)
    events = _send(client, chat)
    assert len(model.work) == 2
    assert events[-1]["type"] == "turn_finished"
    assert _shown(client, chat)[:4] == ["build the thing", "started", "continue", "work 1"]


def test_error_keeps_the_finished_work(client, plan) -> None:  # noqa: F811
    def fail(n: int) -> None:
        if n == 2:
            raise RuntimeError("no network")

    chat = _open(client, HISTORY, FakeModel(["NOT_DONE: x"], on_work=fail))
    events = _send(client, chat)
    assert events[-1]["type"] == "error" and events[-1]["message"] == "no network"
    assert _shown(client, chat)[:4] == ["build the thing", "started", "continue", "work 1"]
    assert not runtime.is_running(chat)


@pytest.mark.parametrize(
    ("text", "prompt"),
    [
        ("/ralph", "continue"),
        (" /ralph \n", "continue"),
        ("/ralph fix  the bug", "fix  the bug"),
        ("/ralphs", None),
        ("use /ralph", None),
        ("", None),
    ],
)
def test_command_parsing(text, prompt) -> None:
    assert turns._ralph_prompt(text) == prompt


def test_marker_is_only_for_restarts() -> None:
    assert session_module.split_at_restart(HISTORY) == ([], HISTORY)
