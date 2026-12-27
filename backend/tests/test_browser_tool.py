"""How the browser tools pass requests to the sandbox and report failures."""

from __future__ import annotations

import json
import shlex

import pytest

from backend.harness.tools import browser


class FakeSandbox:
    def __init__(self, result: tuple[int, str, str]) -> None:
        self.result = result
        self.command = ""
        self.browser_mode = "full"

    def execute(self, command: str) -> tuple[int, str, str]:
        self.command = command
        return self.result


def use(monkeypatch: pytest.MonkeyPatch, *result) -> FakeSandbox:
    sandbox = FakeSandbox(result)
    monkeypatch.setattr(browser, "get_sandbox", lambda: sandbox)
    return sandbox


def test_text_reaches_the_script_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    sandbox = use(monkeypatch, 0, "page", "")
    text = "it's \"$(rm -rf /)\" `x`; שלום"
    assert browser.browser_type(3, text, submit=True) == "page"
    program, script, argument = shlex.split(sandbox.command)
    assert (program, script) == ("python", "/opt/harness/browser.py")
    assert json.loads(argument) == {"action": "type", "ref": 3, "text": text, "submit": True}


def test_failures_are_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    use(monkeypatch, 1, "There is no element 9", "")
    assert browser.browser_click(9) == "[browser error] There is no element 9"
    use(monkeypatch, 124, "", "")
    assert "too long" in browser.browser_open("example.com")


def test_open_passes_the_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    sandbox = use(monkeypatch, 0, "page", "")
    browser.browser_open("example.com")
    request = json.loads(shlex.split(sandbox.command)[2])
    assert request == {"action": "open", "url": "example.com", "mode": "full"}
