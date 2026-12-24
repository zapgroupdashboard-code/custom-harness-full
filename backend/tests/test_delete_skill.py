"""Deleting a skill removes its folder and keeps the last version in git."""

from __future__ import annotations

import subprocess

import pytest

from backend.harness.tools import filesystem, git, registry
from backend.harness import skills  # after the tools, which import it
from backend.tests.test_isolation import _login, client  # noqa: F401  (fixture)


@pytest.fixture()
def workspace(tmp_path, monkeypatch):
    root = tmp_path / "ws"
    root.mkdir()
    for module in (skills, git, filesystem):
        monkeypatch.setattr(module, "WORKSPACE", root)
    for args in (["init"], ["config", "user.name", "t"], ["config", "user.email", "t@t"]):
        subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)
    for name in ("one", "two"):
        skills.write_skill(name, "d", f"Do {name}.", overwrite=False)
    (root / "skills/one/run.py").write_text("x")
    (root / "draft.txt").write_text("x")
    return root


def _git(root, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, capture_output=True, text=True).stdout


def test_agent_deletes_a_skill(workspace) -> None:
    result = registry.dispatch("delete_skill", {"name": "One"}, log=False)
    assert result == "[skill] Deleted skills/one"
    assert not (workspace / "skills/one").exists()
    assert [s["name"] for s in skills.discover_skills()] == ["two"]
    assert "Do one." in _git(workspace, "show", "HEAD~1:skills/one/SKILL.md")
    assert _git(workspace, "show", "HEAD~1:skills/one/run.py") == "x"
    # Nothing else was committed.
    assert _git(workspace, "status", "--short").split() == ["??", "draft.txt", "??", "skills/"]


def test_an_already_committed_skill_is_deleted_too(workspace) -> None:
    _git(workspace, "add", "-A")
    _git(workspace, "commit", "-m", "all")
    assert "Deleted" in skills.remove_skill("one")
    assert _git(workspace, "log", "--format=%s").splitlines() == ["Delete skill one", "all"]


@pytest.mark.parametrize("name", ["", ".", "..", "../ws", "three", "one/..", "skills"])
def test_only_real_skills(workspace, name) -> None:
    assert "does not exist" in skills.remove_skill(name)
    assert len(skills.discover_skills()) == 2


def test_not_deleted_if_it_cannot_be_saved(workspace, monkeypatch) -> None:
    monkeypatch.setattr(skills, "_run_git", lambda *a: "[git exit 128] broken")
    assert "not deleted" in skills.remove_skill("one")
    assert (workspace / "skills/one/SKILL.md").exists()


def test_delete_tool_refuses_skill_files(workspace) -> None:
    result = registry.dispatch("delete", {"path": "skills/one/SKILL.md"}, log=False)
    assert "delete_skill" in result
    assert (workspace / "skills/one/SKILL.md").exists()
    assert "deleted" in registry.dispatch("delete", {"path": "skills/one/run.py"}, log=False)


def test_over_http(workspace, client) -> None:  # noqa: F811
    assert client.delete("/api/skills/one").status_code == 401
    _login(client, "alice")
    assert client.delete("/api/skills/one").json() == {"ok": True}
    assert client.delete("/api/skills/one").status_code == 404
    assert (workspace / "skills/two/SKILL.md").exists()
