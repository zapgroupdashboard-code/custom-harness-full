"""Cross-session memory: the AGENTS.md pattern.

The harness reads AGENTS.md from the workspace at session start and
injects its contents as a second system message. The agent uses its
existing `write` tool to update the file as it learns.
"""

import os
from pathlib import Path

from backend.harness.config import AGENTS_MD_MAX_CHARS, AGENTS_MD_MAX_ENTRY_CHARS
from backend.harness.tools.filesystem import WORKSPACE
from backend.harness.tools.registry import tool

# The valid category names for remember(). Anything else is rejected.
VALID_CATEGORIES = {
    "project_identity",
    "conventions",
    "decisions",
    "gotchas",
    "active_tasks",
}

# Map from category identifier to the section header string in AGENTS.md.
CATEGORY_HEADERS = {
    "project_identity": "## Project Identity",
    "conventions": "## Conventions",
    "decisions": "## Decisions",
    "gotchas": "## Gotchas",
    "active_tasks": "## Active Tasks",
}


# The single memory file for the workspace.
AGENTS_MD_PATH = WORKSPACE / "AGENTS.md"


# The template written when AGENTS.md doesn't yet exist. The section
# headings and inline hints serve as guidance for the model — both
# when reading (it knows what each section is for) and when writing
# (it knows what kind of content belongs where).
AGENTS_MD_TEMPLATE = """# Project Memory

> This file is the agent's durable memory across sessions. The harness
> loads it at the start of every session. Updates happen two ways:
> the `remember(category, entry)` tool for in-session writes, and an
> end-of-session consolidation step that reviews the whole conversation
> and updates this file before the sandbox tears down.

## Project Identity
(What is this project? What does it do? Who is it for?)

## Conventions
(Code style, naming patterns, libraries used, tool preferences.)

## Decisions
(Choices that have been made and the reasoning behind them.)

## Gotchas
(Things to remember about this codebase that might trip up future
sessions — quirks, non-obvious dependencies, common mistakes.)

## Active Tasks
(What's currently being worked on. Clear entries when work completes.)
"""


def load_agents_md() -> str:
    """Read AGENTS.md from the workspace, creating it from a template if missing.

    Returns the file's full contents as a string, ready to be used as
    the content of a system message.
    """
    # Step 1: ensure the file exists. If not, write the template — this is
    # the hard constraint that guarantees the agent never sees a missing-memory
    # state. Parallel to git's auto-init in 3.3.
    if not AGENTS_MD_PATH.exists():
        AGENTS_MD_PATH.write_text(AGENTS_MD_TEMPLATE, encoding="utf-8")

    # Step 2: read and return the contents. The harness will wrap this in
    # a system message before sending it to the model.
    return AGENTS_MD_PATH.read_text(encoding="utf-8")


def list_workspace_files(limit: int = 150) -> str:
    """Workspace paths, one per line, so memory only points to files that exist."""
    paths: list[str] = []
    for folder, subfolders, names in os.walk(WORKSPACE):
        # Hidden folders hold git data and offloaded tool output.
        subfolders[:] = sorted(d for d in subfolders if d != "node_modules" and d[0] != ".")
        for name in sorted(names):
            if len(paths) == limit:
                return "\n".join(paths) + "\n(more files are not listed)"
            paths.append((Path(folder) / name).relative_to(WORKSPACE).as_posix())
    return "\n".join(paths) or "(none)"


def validate_agents_md_structure(text: str) -> bool:
    """Check that all five expected section headers are present.

    Returns True if the text is a valid AGENTS.md structure, False otherwise.
    Used by the end-of-session consolidation step to guard against a
    malformed rewrite from the model.
    """
    return all(header in text for header in CATEGORY_HEADERS.values())


def save_agents_md(text: str) -> None:
    """Atomically write the given text as the new AGENTS.md content.

    Uses write-to-temp-then-rename to guarantee either the whole write
    lands or nothing does. Callers should validate structure first.
    """
    agents_md_path = AGENTS_MD_PATH  # from existing module-level constant
    tmp_path = agents_md_path.with_suffix(".md.tmp")
    tmp_path.write_text(text, encoding="utf-8")
    tmp_path.replace(agents_md_path)


def _entry_ranges(lines: list[str], header: str) -> list[tuple[int, int]]:
    """Line ranges of the section's entries. Indented lines belong to the one above."""
    start = lines.index(header) + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
    starts = [i for i in range(start, end) if lines[i].startswith("- ")]
    ranges = []
    for first in starts:
        last = first + 1
        while last < end and lines[last].startswith((" ", "\t")):
            last += 1
        ranges.append((first, last))
    return ranges


@tool
def remember(category: str, entry: str, replace: str = "") -> str:
    """Add or replace one short entry in a section of AGENTS.md.

    Use this to record something durable during the session — a project
    fact you learned, a convention observed, a decision made, a gotcha
    encountered, or a task now in progress.

    AGENTS.md is sent with every message and has a size limit, so write one
    short sentence. Leave out anything that can be read from a file or a
    skill. If an entry about the same thing exists, replace it.

    Categories:
    - project_identity: what this codebase is, what it does, who uses it
    - conventions: code style, patterns, libraries in use
    - decisions: choices made and the reasoning behind them
    - gotchas: quirks, non-obvious dependencies, things that tripped up prior sessions
    - active_tasks: what's currently being worked on (clear when complete)

    Args:
        category: One of the categories above.
        entry: The text to save. Leave empty, with `replace`, to remove an entry.
        replace: A few exact words from the one entry in this category to
            replace. Leave empty to add a new entry.

    Returns a short confirmation, or an error if nothing was saved.
    """
    # Step 1: validate the input.
    if category not in VALID_CATEGORIES:
        valid = ", ".join(sorted(VALID_CATEGORIES))
        return f"[remember] Invalid category '{category}'. Valid: {valid}"
    entry = " ".join(entry.split())
    replace = replace.strip()
    if not entry and not replace:
        return "[remember] entry is required."
    if len(entry) > AGENTS_MD_MAX_ENTRY_CHARS:
        return (
            f"[remember] Not saved: the entry has {len(entry)} characters and the "
            f"limit is {AGENTS_MD_MAX_ENTRY_CHARS}. Shorten it to what matters later."
        )

    # Step 2: load the current file (auto-creates if missing).
    current = load_agents_md()
    lines = current.split("\n")
    header = CATEGORY_HEADERS[category]
    if header not in lines:
        # load_agents_md always writes the template with all headers present.
        return f"[remember] AGENTS.md is missing the '{header}' section. Aborting write."

    # Step 3: put the entry right below the header, or in place of the old one.
    new = [f"- {entry}"] if entry else []
    if replace:
        found = [r for r in _entry_ranges(lines, header) if replace in "\n".join(lines[r[0] : r[1]])]
        if len(found) != 1:
            return (
                f"[remember] Not saved: `replace` must match exactly one entry in "
                f"{category}, but matches {len(found)}."
            )
        first, last = found[0]
        lines[first:last] = new
    else:
        first = lines.index(header) + 1
        lines[first:first] = new
    updated = "\n".join(lines)

    # Step 4: enforce the limit. A change that makes the file smaller always passes.
    if len(updated) > AGENTS_MD_MAX_CHARS and len(updated) >= len(current):
        return (
            f"[remember] Not saved: AGENTS.md would have {len(updated):,} characters "
            f"and the limit is {AGENTS_MD_MAX_CHARS:,}. Use `replace` to shorten, merge "
            "or remove old entries first."
        )

    # Step 5: atomic write.
    save_agents_md(updated)
    if not entry:
        return f"[remember] Removed from {category}."
    return f"[remember] {'Replaced in' if replace else 'Added to'} {category}: {entry}"
