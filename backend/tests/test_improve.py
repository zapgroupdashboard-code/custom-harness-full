"""Praise makes the agent save what worked into a skill."""

from __future__ import annotations

import subprocess
from types import SimpleNamespace as Obj

import pytest

from backend.harness.core.session import AgentSession
from backend.harness.tools import git, improve, registry
from backend.harness import skills  # after the tools, which import it


@pytest.fixture()
def workspace(tmp_path, monkeypatch):
    for module in (improve, skills, git):
        monkeypatch.setattr(module, "WORKSPACE", tmp_path)
    for args in (["init"], ["config", "user.name", "t"], ["config", "user.email", "t@t"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)
    return tmp_path


def _call(**arguments) -> str:
    arguments = {"skill": "titles", "reason": "liked it", **arguments}
    return registry.dispatch("self_improve", arguments, log=False)


def _log(workspace) -> list[str]:
    result = subprocess.run(
        ["git", "log", "--format=%s"], cwd=workspace, capture_output=True, text=True
    )
    return result.stdout.splitlines()


@pytest.mark.parametrize(
    "text",
    ["great!", "Good job", "PERFECT, now do the next one", "it works", "Love it",
     "מעולה תודה", "זה עובד!", "טוב מאוד", "not sure why but this is great"],
)
def test_praise(text) -> None:
    assert improve.is_praise(text)


@pytest.mark.parametrize(
    "text",
    ["", "not good", "this isn't very good", "it's not great", "לא טוב", "זה לא עובד",
     "greatest common divisor", "goodbye", "fix the bug", "x " * 60 + "make it good"],
)
def test_not_praise(text) -> None:
    assert not improve.is_praise(text)


def test_creates_a_skill_then_adds_lessons(workspace) -> None:
    created = _call(improvement="Keep it under 60 characters.", description="Write\ntitles")
    assert created == "[self_improve] Created skills/titles/SKILL.md."
    assert "Added a lesson" in _call(improvement="Put the brand first.\nThen the model.")
    assert "Added a lesson" in _call(improvement="No emojis.")
    name, description, body = skills.parse_skill_md(
        (workspace / "skills/titles/SKILL.md").read_text(encoding="utf-8")
    )
    assert (name, description) == ("titles", "Write titles")
    assert body == (
        "Keep it under 60 characters.\n\n## Lessons learned\n\n"
        "- Put the brand first.\n  Then the model.\n- No emojis.\n"
    )
    assert _log(workspace) == ["Improve skill titles: liked it"] * 3


def test_changes_one_exact_place(workspace) -> None:
    skills.write_skill("titles", "d", "Max 60 characters. No emojis.", overwrite=False)
    assert "Changed" in _call(improvement="Max 70 characters.", replace="Max 60 characters.")
    text = (workspace / "skills/titles/SKILL.md").read_text(encoding="utf-8")
    assert "Max 70 characters. No emojis." in text
    # The version from before was not committed by anyone, so the tool did it.
    assert _log(workspace)[1] == "Save skill titles before an improvement"
    assert "matches 0" in _call(improvement="x", replace="not there")
    assert (workspace / "skills/titles/SKILL.md").read_text(encoding="utf-8") == text


def test_leaves_other_files_uncommitted(workspace) -> None:
    (workspace / "draft.txt").write_text("x")
    _call(improvement="a", description="d")
    status = subprocess.run(
        ["git", "status", "--short"], cwd=workspace, capture_output=True, text=True
    )
    assert status.stdout.strip() == "?? draft.txt"


def test_refused_calls_change_nothing(workspace) -> None:
    assert "description is required" in _call(improvement="x")
    assert "error" in _call(improvement=" ", description="d")
    assert "error" in _call(improvement="x" * 5000, description="d")
    assert "no skill" in _call(improvement="x", replace="y")
    for bad in ("../../evil", "a/b", ""):
        assert "error" in _call(skill=bad, improvement="x", description="d")
    assert not list(workspace.rglob("SKILL.md"))
    _call(improvement="same", description="d")
    assert "Nothing changed" in _call(improvement="same")


def test_reminder_only_after_the_agent_has_worked(workspace, monkeypatch) -> None:
    reply = Obj(choices=[Obj(message=Obj(content="ok", tool_calls=None))], usage=None)
    session = AgentSession(None, Obj(chat=Obj(send=lambda **_: reply)))
    reminder = {"role": "system", "content": improve.build_praise_reminder()}
    list(session.send("good morning"))
    assert reminder not in session.messages
    list(session.send("make it shorter"))
    assert reminder not in session.messages
    list(session.send("great!"))
    assert session.messages.count(reminder) == 1


def test_hebrew_text_is_saved_and_committed(workspace) -> None:
    result = _call(improvement="כותרת קצרה 🎯", description="כותרות", reason="אהב את הסגנון 🎯")
    assert result == "[self_improve] Created skills/titles/SKILL.md."
    assert "אהב את הסגנון 🎯" in git._run_git("log", "--format=%s")
