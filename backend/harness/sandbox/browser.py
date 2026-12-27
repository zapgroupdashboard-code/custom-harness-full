"""Browser control. Runs INSIDE the sandbox, not in the backend.

The Dockerfile copies this file to /opt/harness/browser.py, so rebuild the
image after changing it. tools/browser.py runs it with one JSON argument:

    python /opt/harness/browser.py '{"action": "open", "url": "https://..."}'

Chromium is started on first use and keeps running, so the page, cookies and
typed text survive between calls. Each call connects to it, acts, prints the
page as text and disconnects.

"open" also takes a mode. "headless" has no window. "full" is normal Chromium
on a virtual screen, which the user can watch and control: Xvnc is both that
screen and the VNC server the backend connects to (see Sandbox.vnc_address).

Things that can be clicked or typed into are numbered in that text, like
[12 link "Prices"]. The number is stored on the element as an attribute, and
is valid until the page is read again.
"""

import glob
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import Error, TimeoutError, sync_playwright

PORT = 9222
CDP_URL = f"http://127.0.0.1:{PORT}"
BROWSER_USER = "browser"
DISPLAY = ":99"
VNC_PORT = 5900
SCREEN = (1280, 900)
MAX_CHARS = 60_000

# Turns the visible page into text, numbering interactive elements from `next`.
READ_JS = r"""
(next) => {
  const REF = "data-agent-ref";
  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "HEAD", "SVG", "IFRAME"]);
  const ROLES = new Set(["button", "link", "checkbox", "radio", "tab", "menuitem", "option",
                         "switch", "combobox", "textbox", "searchbox"]);
  let out = "";
  const clean = (s) => (s || "").replace(/\s+/g, " ").trim();
  const short = (s, n = 120) => (s.length > n ? s.slice(0, n) + "..." : s);

  function kind(el) {
    const tag = el.tagName;
    if (tag === "A" && el.hasAttribute("href")) return "link";
    if (tag === "BUTTON" || tag === "SUMMARY") return "button";
    if (tag === "SELECT") return "select";
    if (tag === "TEXTAREA") return "textbox";
    if (tag === "INPUT") {
      const type = (el.type || "text").toLowerCase();
      if (type === "hidden") return null;
      if (["submit", "button", "reset", "image"].includes(type)) return "button";
      if (["checkbox", "radio", "file"].includes(type)) return type;
      return "textbox";
    }
    if (el.isContentEditable && !(el.parentElement && el.parentElement.isContentEditable)) return "textbox";
    const role = el.getAttribute("role");
    return ROLES.has(role) ? role : null;
  }

  function label(el, what) {
    const own = clean(el.getAttribute("aria-label"));
    const named = clean(el.labels && el.labels[0] && el.labels[0].innerText);
    const img = el.querySelector("img[alt]");
    if (["textbox", "select", "checkbox", "radio", "file"].includes(what)) {
      return own || named || clean(el.placeholder) || clean(el.name) || clean(el.title);
    }
    return clean(el.innerText) || own || clean(el.value) || clean(el.title) || clean(img && img.alt);
  }

  function describe(el, what) {
    el.setAttribute(REF, next);
    let text = `[${next++} ${what} "${short(label(el, what))}"`;
    if (what === "select") {
      const options = [...el.options].map((o) => clean(o.text));
      text += ` selected="${clean(el.selectedOptions[0] && el.selectedOptions[0].text)}"`;
      text += ` options: ${short(options.join(" | "), 400)}`;
    } else if (what === "textbox" && el.value) {
      text += el.type === "password" ? " (filled)" : ` value="${short(clean(el.value))}"`;
    } else if (what === "checkbox" || what === "radio") {
      if (el.checked || el.getAttribute("aria-checked") === "true") text += " checked";
    } else if (what === "link" && el.href && !el.href.startsWith("javascript:")) {
      text += ` ${short(el.href, 200)}`;
    }
    if (el.disabled) text += " disabled";
    return text + "] ";
  }

  function walk(node) {
    if (node.nodeType === Node.TEXT_NODE) {
      const text = node.textContent.replace(/\s+/g, " ");
      if (text.trim()) out += text;
      else if (text && !/\s$/.test(out)) out += " ";
      return;
    }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    node.removeAttribute(REF);
    if (SKIP.has(node.tagName.toUpperCase())) return;
    const style = getComputedStyle(node);
    if (style.display === "none") return;
    const hidden = style.visibility !== "visible";

    const what = hidden ? null : kind(node);
    if (what) {
      const block = !style.display.startsWith("inline");
      if (block) out += "\n";
      out += describe(node, what);
      if (block) out += "\n";
      return;
    }
    const tag = node.tagName;
    if (tag === "BR") { out += "\n"; return; }
    const block = !style.display.startsWith("inline") && style.display !== "contents"
      && style.display !== "table-cell";
    if (block) out += "\n";
    if (/^H[1-6]$/.test(tag)) out += "#".repeat(+tag[1]) + " ";
    if (tag === "LI") out += "- ";
    const children = node.shadowRoot ? node.shadowRoot.childNodes
      : tag === "SLOT" && node.assignedNodes().length ? node.assignedNodes() : node.childNodes;
    for (const child of children) {
      if (hidden && child.nodeType === Node.TEXT_NODE) continue;
      walk(child);
    }
    if (style.display === "table-cell") out += " | ";
    if (block) out += "\n";
  }

  if (document.body) walk(document.body);
  const lines = out.split("\n").map(clean).filter((line) => line && !/^[-#|\s]*$/.test(line));
  return { text: lines.join("\n"), next };
}
"""


class BrowserError(Exception):
    """A problem worth explaining to the agent in one line."""


def is_running() -> bool:
    try:
        urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=1).close()
        return True
    except OSError:
        return False


def running_mode() -> str:
    with urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=2) as response:
        return "headless" if "Headless" in json.load(response)["Browser"] else "full"


def browser_pids() -> list[int]:
    """The main Chromium process, without its helpers (those have --type=)."""
    pids = []
    for path in glob.glob("/proc/[0-9]*/cmdline"):
        try:
            with open(path, "rb") as file:
                command = file.read()
        except OSError:
            continue  # it just ended
        if f"--remote-debugging-port={PORT}".encode() in command and b"--type=" not in command:
            pids.append(int(path.split("/")[2]))
    return pids


def stop_browser(playwright) -> list[dict]:
    """Close Chromium, wait until the next one can use the same profile, and return the cookies.

    The profile does not keep session cookies, which many sites use for sign-ins.
    """
    cookies = []
    try:
        browser = playwright.chromium.connect_over_cdp(CDP_URL)
        cookies = browser.contexts[0].cookies()
        browser.new_browser_cdp_session().send("Browser.close")
    except Error:
        pass  # the connection drops while it closes
    for _ in range(50):
        if not browser_pids():
            return cookies
        time.sleep(0.1)
    for pid in browser_pids():
        os.kill(pid, signal.SIGKILL)
    time.sleep(0.5)
    return cookies


def spawn(command: list[str], **env: str) -> None:
    """Run a program in the background, as a user without root rights."""
    subprocess.Popen(
        command,
        user=BROWSER_USER,
        group=BROWSER_USER,
        extra_groups=[],
        env={"HOME": "/home/browser", "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", **env},
        cwd="/home/browser",
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,  # outlive this script
    )


def start_screen() -> None:
    """Start the virtual screen. It stays on until the sandbox stops."""
    socket = f"/tmp/.X11-unix/X{DISPLAY[1:]}"
    if os.path.exists(socket):
        return
    password = os.environ.get("VNC_PASSWORD")
    if not password:
        raise BrowserError("The live view has no password, so the full browser cannot start.")
    password_file = "/home/browser/.vncpasswd"
    hashed = subprocess.run(
        ["tigervncpasswd", "-f"], input=password.encode(), capture_output=True, check=True
    ).stdout
    with open(password_file, "wb") as file:
        file.write(hashed)
    os.chmod(password_file, 0o600)
    shutil.chown(password_file, BROWSER_USER, BROWSER_USER)
    spawn([
        "Xtigervnc", DISPLAY,
        "-geometry", f"{SCREEN[0]}x{SCREEN[1]}",
        "-depth", "24",
        "-rfbport", str(VNC_PORT),
        "-SecurityTypes", "VncAuth",
        "-PasswordFile", password_file,
        "-AlwaysShared",
    ])
    for _ in range(50):
        if os.path.exists(socket):
            return
        time.sleep(0.1)
    raise BrowserError("The virtual screen did not start.")


def start_browser(mode: str) -> None:
    if is_running():
        return
    pattern = {
        "headless": "/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell",
        "full": "/ms-playwright/chromium-*/*/chrome",
    }[mode]
    found = glob.glob(pattern)
    if not found:
        raise BrowserError("Chromium is not installed in this sandbox image.")
    command = [
        found[0],
        f"--remote-debugging-port={PORT}",
        "--remote-debugging-address=127.0.0.1",
        "--user-data-dir=/home/browser/profile",
        # Chromium's own sandbox needs kernel rights the container lacks.
        "--no-sandbox",
        f"--window-size={SCREEN[0]},{SCREEN[1]}",
    ]
    if mode == "full":
        start_screen()
        command += [
            "--window-position=0,0",
            "--no-first-run",
            "--no-default-browser-check",
            "--password-store=basic",
            "--test-type",  # hides the warning bar about --no-sandbox
        ]
        spawn([*command, "about:blank"], DISPLAY=DISPLAY)
    else:
        spawn([*command, "about:blank"])
    for _ in range(100):
        if is_running():
            return
        time.sleep(0.1)
    raise BrowserError("Chromium did not start.")


def settle(page) -> None:
    """Give the page's own scripts a moment to fill it in."""
    for state, limit in (("domcontentloaded", 10_000), ("load", 5_000), ("networkidle", 3_000)):
        try:
            page.wait_for_load_state(state, timeout=limit)
        except TimeoutError:
            pass


def read_page(page, find: str = "") -> str:
    parts, number = [], 1
    for frame in page.frames:
        try:
            result = frame.evaluate(READ_JS, number)
        except Error:
            continue  # the frame went away, or cannot be scripted
        number = result["next"]
        if result["text"]:
            title = "" if frame is page.main_frame else f"--- frame {frame.url[:120]}\n"
            parts.append(title + result["text"])
    text = "\n".join(parts)

    if find:
        lines = text.split("\n")
        hits = [i for i, line in enumerate(lines) if find.lower() in line.lower()]
        # Two lines either side, so a match comes with its price, button, etc.
        keep = sorted({j for i in hits for j in range(max(0, i - 2), min(len(lines), i + 3))})
        shown, last = [], None
        for j in keep:
            if last is not None and j != last + 1:
                shown.append("...")
            shown.append(lines[j])
            last = j
        text = f'{len(hits)} lines contain "{find}"\n' + "\n".join(shown)

    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + "\n[page cut here; use browser_read with find to search all of it]"
    return f"URL: {page.url}\nTitle: {page.title()}\n\n{text or '(no visible text)'}"


def element(page, ref: int):
    for frame in page.frames:
        found = frame.locator(f'[data-agent-ref="{int(ref)}"]')
        if found.count():
            return found.first
    raise BrowserError(f"There is no element {ref} on the page now. Call browser_read for new numbers.")


def run(request: dict) -> str:
    action = request["action"]
    if action != "open" and not is_running():
        raise BrowserError("No page is open. Call browser_open first.")

    with sync_playwright() as playwright:
        cookies = []
        if action == "open":
            mode = request.get("mode", "headless")
            if is_running() and running_mode() != mode:
                cookies = stop_browser(playwright)
            start_browser(mode)
        browser = playwright.chromium.connect_over_cdp(CDP_URL)
        context = browser.contexts[0]
        if cookies:
            context.add_cookies(cookies)
        page = context.pages[0] if context.pages else context.new_page()
        note = ""

        if action == "open":
            url = request["url"].strip()
            if not re.match(r"^[a-z][a-z0-9+.-]*:(//|[a-z])", url, re.I):
                url = "https://" + url
            if not re.match(r"^https?://", url, re.I):
                raise BrowserError("Only http and https addresses can be opened.")
            response = page.goto(url, wait_until="domcontentloaded", timeout=30_000)
            if response is not None and response.status >= 400:
                note = f"The site answered with HTTP status {response.status}.\n"
        elif action == "click":
            before = list(context.pages)
            element(page, request["ref"]).click(timeout=8_000)
            page.wait_for_timeout(500)
            opened = [p for p in context.pages if p not in before]
            if opened:
                # One tab at a time: carry on in the new one.
                note = f"This opened a new tab. The previous page was {page.url}\n"
                for old in before:
                    old.close()
                page = opened[-1]
        elif action == "type":
            target = element(page, request["ref"])
            if target.evaluate("e => e.tagName") == "SELECT":
                target.select_option(label=request["text"], timeout=8_000)
            else:
                target.fill(request["text"], timeout=8_000)
            if request.get("submit"):
                target.press("Enter")
                page.wait_for_timeout(500)
        elif action != "read":
            raise BrowserError(f"Unknown action {action}")

        settle(page)
        return note + read_page(page, request.get("find", ""))


if __name__ == "__main__":
    try:
        print(run(json.loads(sys.argv[1])))
    except (BrowserError, Error) as error:
        # Playwright adds a long call log after the first lines; drop it.
        print(str(error).split("Call log:")[0].strip()[:600])
        sys.exit(1)
