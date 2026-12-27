"""Browser tools: open web pages in Chromium and act on them.

The browser lives in the sandbox. These functions only pass a request to
/opt/harness/browser.py there (source: harness/sandbox/browser.py).
"""

import json
import shlex

from backend.harness.config import BROWSER_MODE
from backend.harness.sandbox import SandboxUnavailable
from backend.harness.tools.bash import get_sandbox
from backend.harness.tools.registry import tool


def _browser(**request) -> str:
    sandbox = get_sandbox()
    if sandbox is None:
        return "[browser error] Sandbox not initialized."
    command = f"python /opt/harness/browser.py {shlex.quote(json.dumps(request))}"
    try:
        exit_code, stdout, stderr = sandbox.execute(command)
    except SandboxUnavailable as e:
        return f"[browser error] {e}"
    if exit_code == 124:
        return "[browser error] The page took too long to respond."
    if exit_code != 0:
        return f"[browser error] {(stdout.strip() or stderr.strip())[-800:]}"
    return stdout


@tool
def browser_open(url: str) -> str:
    """Open a web page in a real browser and return its visible text.

    JavaScript runs, so this works on pages where curl returns an empty shell.
    Links, buttons and fields are numbered in the text, like [12 link "Prices"].
    Pass that number to browser_click or browser_type. The page stays open
    between calls.
    """
    sandbox = get_sandbox()
    mode = sandbox.browser_mode if sandbox is not None else BROWSER_MODE
    return _browser(action="open", url=url, mode=mode)


@tool
def browser_read(find: str = "") -> str:
    """Return the text of the page that is open now, with fresh numbers.

    On a long page, pass find to get only the lines containing that text,
    with the lines around them.
    """
    return _browser(action="read", find=find)


@tool
def browser_click(ref: int) -> str:
    """Click the link, button or checkbox with this number and return the page.

    Numbers change after every browser call; use the ones from the latest result.
    """
    return _browser(action="click", ref=ref)


@tool
def browser_type(ref: int, text: str, submit: bool = False) -> str:
    """Fill the field with this number, replacing its text, and return the page.

    For a dropdown, pass the visible text of the option. Set submit to true to
    press Enter afterwards, for example in a search box.
    """
    return _browser(action="type", ref=ref, text=text, submit=submit)
