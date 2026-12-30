"""Filesystem tools: read, write, list, delete — all bounded to the workspace."""

from pathlib import Path
from backend.harness.tools.registry import tool
from backend.harness.config import PLAN_FILENAME, WORKSPACE




def _resolve_path(path: str) -> Path:
    """
    Resolve `path` against the workspace and confirm it stays inside.

    Raises ValueError if the resolved path escapes WORKSPACE — this is the
    hard constraint that prevents the agent from reading or modifying
    anything outside its sandbox.
    """
    # Step 1: join the user-supplied path against the workspace, then canonicalize.
    # Canonicalization expands `..` segments — without it, `../../../etc/passwd`
    # would slip past the check below.
    target = (WORKSPACE / path).resolve()

    # Step 2: confirm the canonical path is still inside WORKSPACE.
    # If `..` walked the path out of the workspace, this catches it.
    if not target.is_relative_to(WORKSPACE):
        raise ValueError(f"path escapes workspace: {path}")

    return target


def _is_plan_file(path: str) -> bool:
    """True if `path` resolves to workspace/plan.md (catches ./plan.md, PLAN.md, a/../plan.md)."""
    try:
        return _resolve_path(path) == (WORKSPACE / PLAN_FILENAME).resolve()
    except ValueError:
        return False

def internal_script(path: str) -> bool:
    """True if `path` resolves to workspace/plan.md (catches ./plan.md, PLAN.md, a/../plan.md)."""
    try:
        return _resolve_path(path) == (WORKSPACE / PLAN_FILENAME).resolve()
    except ValueError:
        return False

@tool
def read(path: str) -> str:
    """Read the contents of a file from the workspace, by path."""
    # Resolve safely, then read the file's text content in one call.
    return _resolve_path(path).read_text(encoding="utf-8")



@tool
def write(path: str, content: str) -> str:
    """Write content to a file in the workspace.


    Overwrites the file if it exists; creates it (and any parent
    directories) if it doesn't. Path is relative to the workspace root.

    Cannot be used to write AGENTS.md — that file is memory-managed
    via the `remember` tool. Use `remember(category, entry)` instead.

    Cannot be used to write plan.md — that file is plan-managed via
    the `update_plan` tool. Use `update_plan(task, status)` instead.

    Cannot be used to write skills/<name>/SKILL.md — those files are
    skill-managed via `add_skill` and `update_skill`

    IF file related to skill then move to the skill folder
    .
    """
    # Step 1a: refuse AGENTS.md — memory writes must go through remember().
    if path == "AGENTS.md" or path.endswith("/AGENTS.md"):
        return (
            "[write] AGENTS.md is memory-managed. Use the `remember` tool "
            "with a category and entry instead of write()."
        )

    # Step 1b: refuse plan.md — plan writes must go through update_plan(). 
    if _is_plan_file(path):
        return (
            f"[write] {PLAN_FILENAME} is plan-managed. Use the `update_plan` "
            f"tool with task and status arguments instead of write()."
        )

    # Step 1c: refuse SKILL.md — skill writes go through add_skill/update_skill.
    from backend.harness.skills import is_skill_file

    if is_skill_file(path):
        return (
            "[write] SKILL.md is skill-managed. Use add_skill or update_skill "
            "instead of write()."
        )

    # Step 2: (existing logic unchanged)
    resolved = _resolve_path(path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(content, encoding="utf-8")
    return f"wrote {path}"



@tool
def list(path: str = ".") -> str:
    """List the files and directories at the given path inside the workspace.
    Defaults to the workspace root. Returns one entry per line."""
    # Step 1: resolve the path safely. Defaults to workspace root.
    target = _resolve_path(path)

    # Step 2: refuse if the target isn't a directory — return an error string.
    if not target.is_dir():
        return f"error: not a directory: {path}"

    # Step 3: sort entries for deterministic output; append `/` to directories
    # so the model can distinguish them from files at a glance.
    entries = sorted(target.iterdir())
    return "\n".join(e.name + ("/" if e.is_dir() else "") for e in entries)

@tool
def mkdir(path: str) -> str:
    """Create a directory in the workspace, including any parent directories.
    No error if the directory already exists."""
    # Step 1: resolve the target path safely.
    target = _resolve_path(path)

    # Step 2: create the directory tree. `parents=True` builds the full chain
    # so the agent can create nested paths in one call. `exist_ok=True` makes
    # re-creating an existing directory a no-op rather than an error.
    target.mkdir(parents=True, exist_ok=True)

    return f"created directory {path}"

@tool
def moveTodir(path: str, directory: str) -> str:
    """Move a file into another directory in the workspace, keeping its name.

    Creates the directory if it doesn't exist. Will not move directories
    or overwrite an existing file. Both paths are relative to the
    workspace root.

    Cannot move plan.md, AGENTS.md or skills/<name>/SKILL.md — those
    files are managed by their own tools.
    """
    # Step 1: resolve both paths safely.
    source = _resolve_path(path)
    target_dir = _resolve_path(directory)
    target = target_dir / source.name

    # Step 2: refuse managed files, both as the source and as the destination.
    from backend.harness.skills import is_skill_file

    for candidate in (source, target):
        relative = candidate.relative_to(WORKSPACE).as_posix()
        if _is_plan_file(relative):
            return f"[moveTodir] {PLAN_FILENAME} is plan-managed and cannot be moved."
        if candidate.name.lower() == "agents.md":
            return "[moveTodir] AGENTS.md is memory-managed and cannot be moved."
        if is_skill_file(relative):
            return "[moveTodir] SKILL.md is skill-managed and cannot be moved."

    # Step 3: check that the move is possible.
    if not source.is_file():
        return f"error: not a file: {path}"
    if target_dir.exists() and not target_dir.is_dir():
        return f"error: not a directory: {directory}"
    if target.exists():
        return f"error: {source.name} already exists in {directory}"



@tool
def delete(path: str) -> str:
    """Delete a file from the workspace. Will not delete directories."""
    # Step 1: refuse plan.md — deleting it would drop every task.
    if _is_plan_file(path):
        return (
            f"[delete] {PLAN_FILENAME} is plan-managed. Mark tasks done with "
            f"`update_plan` instead of deleting the plan."
        )

    # Step 1b: refuse SKILL.md — delete_skill saves it in git and removes the folder.
    from backend.harness.skills import is_skill_file
    if is_skill_file(path):
        return "[delete] SKILL.md is skill-managed. Use delete_skill, if the user asked for it."

    # Step 1c: resolve the path safely.
    target = _resolve_path(path)

    # Step 2: refuse directories — recursive delete is too high blast-radius
    # for Chapter 3 (workspace is on the host). The constraint loosens in Chapter 5.
    if target.is_dir():
        return f"error: refusing to delete directory: {path}"

    # Step 3: delete the file and confirm.
    target.unlink()
    return f"deleted {path}"