"""AGENTS.md is sent with every message, so it must stay small."""

from __future__ import annotations

from types import SimpleNamespace as Obj

import pytest

from backend.harness.core import session
from backend.harness.memory import agents_md
from backend.harness.tools import registry


@pytest.fixture()
def path(tmp_path, monkeypatch):
    monkeypatch.setattr(agents_md, "AGENTS_MD_PATH", tmp_path / "AGENTS.md")
    return tmp_path / "AGENTS.md"


def _limit(monkeypatch, value: int) -> None:
    monkeypatch.setattr(agents_md, "AGENTS_MD_MAX_CHARS", value)
    monkeypatch.setattr(session, "AGENTS_MD_MAX_CHARS", value)


def _remember(entry: str, category: str = "decisions", **extra) -> str:
    arguments = {"category": category, "entry": entry, **extra}
    return registry.dispatch("remember", arguments, log=False)


def _entries(path) -> list[str]:
    return [x for x in path.read_text(encoding="utf-8").splitlines() if x.startswith(("- ", "  "))]


def test_add_replace_remove(path) -> None:
    assert "Added" in _remember("Use  Redis\nfor cache")
    assert "Added" in _remember("ענף ראשי: main")
    assert "Replaced" in _remember("Use Valkey for cache", replace="Redis")
    assert _entries(path) == ["- ענף ראשי: main", "- Use Valkey for cache"]
    assert "Removed" in _remember("", replace="Valkey")
    assert _entries(path) == ["- ענף ראשי: main"]


def test_replace_takes_the_whole_entry_of_one_section(path) -> None:
    path.write_text(
        agents_md.AGENTS_MD_TEMPLATE.replace(
            "## Decisions\n", "## Decisions\n- Old thing:\n  - detail one\n- Other old\n"
        ).replace("## Gotchas\n", "## Gotchas\n- detail one elsewhere\n"),
        encoding="utf-8",
    )
    assert "matches 2" in _remember("x", replace="ld")
    assert "matches 0" in _remember("x", replace="nowhere")
    assert "Replaced" in _remember("New", replace="detail one")
    assert _entries(path) == ["- New", "- Other old", "- detail one elsewhere"]


def test_limits(path, monkeypatch) -> None:
    assert "300" in _remember("x" * 301)
    assert "required" in _remember(" ")
    _remember("a" * 200)
    size = len(path.read_text(encoding="utf-8"))
    _limit(monkeypatch, size + 20)
    before = path.read_text(encoding="utf-8")
    assert "Not saved" in _remember("b" * 100)
    assert path.read_text(encoding="utf-8") == before
    assert "Added" in _remember("short")
    # Already over the limit: smaller is allowed, bigger is not.
    _limit(monkeypatch, 100)
    assert "Not saved" in _remember("c" * 250, replace="aaa")
    assert "Replaced" in _remember("c" * 50, replace="aaa")


def _consolidate(monkeypatch, *replies) -> tuple[str, list]:
    calls: list = []
    queue = list(replies)

    def send(**arguments):
        calls.append(list(arguments["messages"]))
        return Obj(choices=[Obj(message=Obj(content=queue.pop(0)))])

    return session.consolidate_memory([], Obj(chat=Obj(send=send))), calls


def _file(extra: str = "") -> str:
    return "\n".join(agents_md.CATEGORY_HEADERS.values()) + extra


def test_session_end_shortens_a_long_result(path, monkeypatch) -> None:
    _limit(monkeypatch, 500)
    result, calls = _consolidate(monkeypatch, _file("x" * 1000), _file("- short"))
    assert result == "Memory updated."
    assert path.read_text(encoding="utf-8") == _file("- short")
    assert "Size limit: 500" in calls[0][-1]["content"]
    assert len(calls) == 2


def test_session_end_never_makes_a_big_file_bigger(path, monkeypatch) -> None:
    _limit(monkeypatch, 500)
    before = agents_md.load_agents_md()
    assert len(before) > 500
    long = _file("x" * 3000)
    result, _ = _consolidate(monkeypatch, long, long, long)
    assert "Keeping current" in result
    assert path.read_text(encoding="utf-8") == before


def test_a_short_result_needs_one_call(path, monkeypatch) -> None:
    result, calls = _consolidate(monkeypatch, _file("- fine"))
    assert (result, len(calls)) == ("Memory updated.", 1)


def test_session_end_knows_which_files_exist(path, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(agents_md, "WORKSPACE", tmp_path)
    for name in ("notes.md", "skills/a/SKILL.md", ".git/config", "node_modules/x/y.js"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x")
    _, calls = _consolidate(monkeypatch, _file())
    prompt = calls[0][-1]["content"]
    assert "notes.md" in prompt and "skills/a/SKILL.md" in prompt
    assert ".git/config" not in prompt and "y.js" not in prompt
    assert agents_md.list_workspace_files(limit=1).endswith("(more files are not listed)")


def test_an_empty_reply_is_asked_again(path, monkeypatch) -> None:
    result, calls = _consolidate(monkeypatch, "", _file("- fine"))
    assert (result, len(calls)) == ("Memory updated.", 2)
    result, _ = _consolidate(monkeypatch, "", None, "")
    assert "empty" in result
    assert path.read_text(encoding="utf-8") == _file("- fine")
