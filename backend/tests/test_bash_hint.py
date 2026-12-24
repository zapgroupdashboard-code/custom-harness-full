"""A missing Python package should come back with instructions to install it."""

from __future__ import annotations

import pytest

from backend.harness.tools import bash as bash_module


class FakeSandbox:
    def __init__(self, exit_code: int, stderr: str) -> None:
        self.result = (exit_code, "", stderr)

    def execute(self, command: str) -> tuple[int, str, str]:
        return self.result


def run(monkeypatch: pytest.MonkeyPatch, exit_code: int, stderr: str) -> str:
    monkeypatch.setattr(bash_module, "get_sandbox", lambda: FakeSandbox(exit_code, stderr))
    return bash_module.bash("python3 script.py")


def test_missing_module_adds_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    output = run(monkeypatch, 1, "ModuleNotFoundError: No module named 'bs4.element'")
    assert "[bash exit 1]" in output
    assert "If 'bs4' is a third-party package" in output
    assert "pip install" in output


def test_other_errors_have_no_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "[hint]" not in run(monkeypatch, 1, "ValueError: bad input")


def test_success_has_no_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "[hint]" not in run(monkeypatch, 0, "ModuleNotFoundError: No module named 'bs4'")


@pytest.mark.parametrize(
    ("missing", "package"),
    [("cheerio", "cheerio"), ("lodash/get", "lodash"), ("@scope/pkg/sub", "@scope/pkg")],
)
def test_missing_node_package_adds_install_hint(
    monkeypatch: pytest.MonkeyPatch, missing: str, package: str
) -> None:
    output = run(monkeypatch, 1, f"Error: Cannot find module '{missing}'")
    assert f'npm install {package}")' in output


def test_missing_local_node_file_has_no_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "[hint]" not in run(monkeypatch, 1, "Error: Cannot find module './util'")
    assert "[hint]" not in run(monkeypatch, 1, "Error: Cannot find module '/workspace/a.js'")


def test_node_and_npm_are_allowed_but_rm_is_not() -> None:
    assert bash_module._check_policy("npm install cheerio && node app.js") is None
    assert bash_module._check_policy("npm install cheerio && rm -rf .") is not None
