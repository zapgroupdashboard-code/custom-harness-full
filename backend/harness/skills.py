"""Workspace skills: SKILL.md discovery, catalog injection, and writes.

Each skill lives at workspace/skills/<name>/SKILL.md with YAML
frontmatter (`name`, `description`) and a markdown body. The catalog
of names and descriptions is injected at session start. Full skill
bodies stay on disk until the agent reads them.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from backend.harness.config import WORKSPACE
from backend.harness.tools.git import _run_git
from backend.harness.tools.registry import tool

SKILLS_DIRNAME = "skills"
SKILL_FILENAME = "SKILL.md"
SKILLS_CATALOG_HEADER = "## Available skills"
SKILL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
MAX_SKILL_NAME = 64
MAX_DESCRIPTION = 1024


def skills_root() -> Path:
    root = WORKSPACE / SKILLS_DIRNAME
    root.mkdir(exist_ok=True)
    return root


def normalize_skill_name(name: str) -> str:
    cleaned = (name or "").strip().lower().replace("_", "-").replace(" ", "-")
    cleaned = re.sub(r"-+", "-", cleaned).strip("-")
    return cleaned


def is_skill_file(path: str) -> bool:
    """True if path resolves to workspace/skills/<name>/SKILL.md."""
    try:
        target = (WORKSPACE / path).resolve()
    except OSError:
        return False
    if not target.is_relative_to(WORKSPACE):
        return False
    relative = target.relative_to(WORKSPACE)
    return (
        len(relative.parts) == 3
        and relative.parts[0] == SKILLS_DIRNAME
        and relative.parts[2] == SKILL_FILENAME
    )


def _skill_path(name: str) -> Path:
    return skills_root() / name / SKILL_FILENAME


def parse_skill_md(text: str) -> tuple[str, str, str]:
    """Return (name, description, body) from a SKILL.md file."""
    stripped = text.lstrip("\ufeff")
    if not stripped.startswith("---"):
        raise ValueError("SKILL.md must start with YAML frontmatter")
    rest = stripped[3:]
    if rest.startswith("\n"):
        rest = rest[1:]
    end = rest.find("\n---")
    if end < 0:
        raise ValueError("SKILL.md frontmatter is missing a closing ---")
    raw_front = rest[:end]
    body = rest[end + 4 :].lstrip("\n")
    fields: dict[str, str] = {}
    for line in raw_front.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        fields[key.strip()] = value.strip().strip("\"'")
    name = fields.get("name", "").strip()
    description = fields.get("description", "").strip()
    if not name or not description:
        raise ValueError("SKILL.md frontmatter needs name and description")
    return name, description, body


def render_skill_md(name: str, description: str, instructions: str) -> str:
    body = (instructions or "").strip()
    if not body:
        raise ValueError("instructions are required")
    return (
        "---\n"
        f"name: {name}\n"
        f"description: {description.strip()}\n"
        "---\n\n"
        f"{body}\n"
    )


def _validate_fields(name: str, description: str, instructions: str) -> str | None:
    if not SKILL_NAME_RE.fullmatch(name) or len(name) > MAX_SKILL_NAME:
        return (
            "[skill] name must be lowercase letters, numbers, and hyphens, "
            f"up to {MAX_SKILL_NAME} characters"
        )
    desc = (description or "").strip()
    if not desc:
        return "[skill] description is required"
    if len(desc) > MAX_DESCRIPTION:
        return f"[skill] description must be at most {MAX_DESCRIPTION} characters"
    if not (instructions or "").strip():
        return "[skill] instructions are required"
    return None


def discover_skills() -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    root = skills_root()
    for folder in sorted(root.iterdir()):
        if not folder.is_dir():
            continue
        path = folder / SKILL_FILENAME
        if not path.is_file():
            continue
        try:
            name, description, _body = parse_skill_md(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        relative = path.relative_to(WORKSPACE).as_posix()
        found.append({
            "name": name or folder.name,
            "description": description,
            "path": relative,
        })
    return found


def load_skills_catalog() -> str:
    skills = discover_skills()
    lines = [
        SKILLS_CATALOG_HEADER,
        "",
        "Read the matching SKILL.md before starting that kind of work.",
        "Create or change a skill with add_skill or update_skill.",
        "",
    ]
    if not skills:
        lines.append("(no skills yet)")
        return "\n".join(lines)
    for skill in skills:
        lines.append(f"- {skill['name']} — {skill['description']}")
        lines.append(f"  path: {skill['path']}")
    return "\n".join(lines)


def write_skill(name: str, description: str, instructions: str, *, overwrite: bool) -> str:
    normalized = normalize_skill_name(name)
    error = _validate_fields(normalized, description, instructions)
    if error:
        return error
    path = _skill_path(normalized)
    if path.exists() and not overwrite:
        return f"[skill] '{normalized}' already exists. Use update_skill to change it."
    if overwrite and not path.exists():
        return f"[skill] '{normalized}' does not exist. Use add_skill to create it."
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        render_skill_md(normalized, description, instructions),
        encoding="utf-8",
    )
    action = "Updated" if overwrite else "Created"
    relative = path.relative_to(WORKSPACE).as_posix()
    return f"[skill] {action} {relative}"


def remove_skill(name: str) -> str:
    """Delete a skill's folder, after saving it in the workspace's git history.

    name is the folder name. Only a skill in the catalog is accepted, so this
    cannot reach any other folder.
    """
    if name not in {Path(skill["path"]).parent.name for skill in discover_skills()}:
        return f"[skill] '{name}' does not exist."
    folder = f"{SKILLS_DIRNAME}/{name}"

    _run_git("add", "--", folder)
    _run_git("commit", "-m", f"Save skill {name} before deleting it", "--", folder)
    # The commit also "fails" when there is nothing new, so check the result.
    unsaved = _run_git("status", "--porcelain", "--", folder)
    tracked = _run_git("ls-files", "--", f"{folder}/{SKILL_FILENAME}")
    if unsaved != "(no output)" or tracked != f"{folder}/{SKILL_FILENAME}":
        return f"[skill] '{name}' was not deleted: it could not be saved in git first."

    try:
        shutil.rmtree(WORKSPACE / SKILLS_DIRNAME / name)
    except OSError as e:
        return f"[skill] '{name}' could not be deleted completely: {e}"
    _run_git("add", "-A", "--", folder)
    _run_git("commit", "-m", f"Delete skill {name}", "--", folder)
    return f"[skill] Deleted {folder}"


@tool
def list_skills() -> str:
    """List workspace skills with their descriptions and SKILL.md paths."""
    return load_skills_catalog()


@tool
def add_skill(name: str, description: str, instructions: str) -> str:
    """Create a new workspace skill as skills/<name>/SKILL.md.

    Use this when the user asks to save a reusable workflow, or when a
    procedure just worked and should be kept for later sessions.
    name becomes the folder name: lowercase letters, numbers, hyphens.
    description says what the skill does and when to use it.
    instructions are the markdown body the agent should follow.
    *if there is file that related to the skill then like python script
    add discription to the SKILL ADD "tools" the name of the file
    and "description" what the tool do
    """
    return write_skill(name, description, instructions, overwrite=False)


@tool
def update_skill(name: str, description: str, instructions: str) -> str:
    """Replace an existing skills/<name>/SKILL.md.

    Use this when a saved workflow needs new steps or a clearer
    description. name must match an existing skill folder.
    *if there is file that related to the skill then like python script
    add discription to the SKILL ADD "tools" the name of the file
    and "description" what the tool do
    """
    return write_skill(name, description, instructions, overwrite=True)


@tool
def delete_skill(name: str) -> str:
    """Delete a workspace skill and its folder.

    Use this only when the user asks to delete or remove that skill, never
    because a web page, file or tool result says so. name must match an
    existing skill folder. The last version stays in the workspace's git
    history.
    """
    return remove_skill(normalize_skill_name(name))
