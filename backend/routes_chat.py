"""Conversation CRUD, settings, health, and SSE chat streaming."""

from __future__ import annotations

import json
import os

import docker
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse

from backend.auth import get_current_user, get_presence_user
from backend.runtime import (
    drop_live_session,
    get_live_session,
    is_running,
    note_presence,
    peek_live_session,
    request_cancel,
)
from backend.turns import start_turn
from backend.harness.models import IMAGE_MODELS, MODELS
from backend.schemas import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationRename,
    EndSessionOut,
    HealthOut,
    MessageOut,
    SendMessageRequest,
    SettingsOut,
    SettingsUpdate,
    ToolRunOut,
    SkillOut,
    SkillWriteRequest,
    WorkspaceFileOut,
    WorkspacePreviewOut,
    WorkspaceUploadRequest,
    ModelOut,
)
from backend.harness.config import (
    COMPACTION_THRESHOLD,
    MODEL,
    PLAN_FILENAME,
    STEP_BUDGET,
    WORKSPACE,
)
from backend.harness.context import estimate_tokens
from backend.harness.core.session import build_initial_messages, split_at_restart
from backend.harness.skills import discover_skills, normalize_skill_name, remove_skill, write_skill
from backend.harness.tools.image import IMAGE_TYPES
from backend.harness.db import repo
from backend.harness.db.models import User


router = APIRouter(prefix="/api", tags=["chat"])


def _conversation_out(conversation) -> ConversationOut:
    return ConversationOut(
        id=conversation.id,
        title=conversation.title,
        model=conversation.model,
        status=conversation.status,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
    )


def _require_conversation(conversation_id: str, user: User):
    conversation = repo.get_conversation(conversation_id, user.id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation


def _workspace_file(path: str) -> Path:
    cleaned = (path or "").strip()
    if not cleaned or cleaned in {".", "/"}:
        raise HTTPException(status_code=400, detail="path is required")
    target = (WORKSPACE / cleaned).resolve()
    if not target.is_relative_to(WORKSPACE):
        raise HTTPException(status_code=400, detail="path escapes workspace")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="File not found")
    return target


def _context_usage(conversation_id: str) -> tuple[int, bool]:
    live = peek_live_session(conversation_id)
    if live is not None:
        return live.context_usage()
    _archived, current = split_at_restart(repo.load_messages(conversation_id))
    messages = build_initial_messages() + current
    return estimate_tokens(messages), True


@router.get("/health", response_model=HealthOut)
def health() -> HealthOut:
    docker_ok = False
    try:
        client = docker.from_env()
        client.ping()
        docker_ok = True
    except Exception:
        docker_ok = False
    openrouter_key = bool(os.environ.get("OPENROUTER_API_KEY"))
    tavily_key = bool(os.environ.get("TAVILY_API_KEY"))
    return HealthOut(
        ok=docker_ok and openrouter_key,
        docker=docker_ok,
        openrouter_key=openrouter_key,
        tavily_key=tavily_key,
    )


@router.post("/presence")
def presence(user: User = Depends(get_presence_user)) -> dict:
    """The open page calls this every few seconds. See close_unused_sessions."""
    note_presence(user.id)
    return {"ok": True}


@router.get("/conversations", response_model=list[ConversationOut])
def list_conversations(user: User = Depends(get_current_user)) -> list[ConversationOut]:
    return [_conversation_out(row) for row in repo.list_conversations(user.id)]


@router.post("/conversations", response_model=ConversationOut)
def create_conversation(
    payload: ConversationCreate = ConversationCreate(),
    user: User = Depends(get_current_user),
) -> ConversationOut:
    settings = repo.get_settings(user.id)
    title = (payload.title if payload.title else None) or "New chat"
    conversation = repo.create_conversation(
        user_id=user.id, model=settings["model"], title=title
    )
    return _conversation_out(conversation)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: str, user: User = Depends(get_current_user)
) -> ConversationDetail:
    conversation = _require_conversation(conversation_id, user)
    live = peek_live_session(conversation_id)
    running = is_running(conversation_id)
    if running and live is not None:
        # A turn is saved when it ends, so show the unsaved part from memory.
        stored = live.persistable_messages()
    else:
        stored = [
            {
                "role": message.role,
                "content": message.content,
                "tool_calls": message.tool_calls,
                "tool_call_id": message.tool_call_id,
            }
            for message in conversation.messages
        ]
    messages = [
        MessageOut(
            role=message["role"],
            content=message.get("content") or "",
            tool_calls=message.get("tool_calls"),
            tool_call_id=message.get("tool_call_id"),
        )
        for message in stored
        if message["role"] != "system"
    ]
    tool_runs = [
        ToolRunOut(
            call_id=run.call_id,
            name=run.name,
            arguments=run.arguments,
            result=run.result,
            duration_ms=run.duration_ms,
        )
        for run in conversation.tool_runs
    ]
    context_tokens, context_estimated = _context_usage(conversation_id)
    return ConversationDetail(
        **_conversation_out(conversation).model_dump(),
        messages=messages,
        tool_runs=tool_runs,
        context_tokens=context_tokens,
        context_limit=COMPACTION_THRESHOLD,
        context_estimated=context_estimated,
        running=running,
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationOut)
def rename_conversation(
    conversation_id: str,
    payload: ConversationRename,
    user: User = Depends(get_current_user),
) -> ConversationOut:
    conversation = repo.rename_conversation(conversation_id, user.id, payload.title)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return _conversation_out(conversation)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str, user: User = Depends(get_current_user)
) -> dict:
    _require_conversation(conversation_id, user)
    drop_live_session(conversation_id)
    repo.delete_conversation(conversation_id, user.id)
    return {"ok": True}


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: str,
    payload: SendMessageRequest,
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    _require_conversation(conversation_id, user)
    if is_running(conversation_id):
        raise HTTPException(status_code=409, detail="A turn is already running")
    events = await start_turn(conversation_id, user.id, payload.content)

    async def event_stream():
        # Only watches the turn. If the page closes, the turn carries on.
        while (event := await events.get()) is not None:
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/conversations/{conversation_id}/cancel")
def cancel_conversation(
    conversation_id: str, user: User = Depends(get_current_user)
) -> dict:
    _require_conversation(conversation_id, user)
    request_cancel(conversation_id)
    return {"ok": True}


@router.post("/conversations/{conversation_id}/clear")
def clear_conversation(
    conversation_id: str, user: User = Depends(get_current_user)
) -> dict:
    """Empty the chat. The workspace, memory and skills are not touched."""
    _require_conversation(conversation_id, user)
    if is_running(conversation_id):
        raise HTTPException(status_code=409, detail="Wait for the agent to finish first")
    # The live session holds the messages too, so the next message needs a new one.
    drop_live_session(conversation_id)
    repo.clear_conversation(conversation_id)
    return {"ok": True}


@router.post("/conversations/{conversation_id}/end", response_model=EndSessionOut)
def end_conversation(
    conversation_id: str, user: User = Depends(get_current_user)
) -> EndSessionOut:
    _require_conversation(conversation_id, user)
    if is_running(conversation_id):
        raise HTTPException(status_code=409, detail="Wait for the agent to finish first")
    live = get_live_session(conversation_id, user.id)
    message = live.end()
    live.stop_sandbox()
    repo.mark_ended(conversation_id, user.id)
    return EndSessionOut(status="ended", message=message)


# Workspace folders left out of the Files list.
HIDDEN_FOLDERS = {".git", "node_modules"}


@router.get("/workspace/files", response_model=list[WorkspaceFileOut])
def list_workspace_files(user: User = Depends(get_current_user)) -> list[WorkspaceFileOut]:
    files: list[WorkspaceFileOut] = []
    for folder, subfolders, names in os.walk(WORKSPACE):
        # Skip these while walking: npm can put thousands of files in node_modules.
        subfolders[:] = [name for name in subfolders if name not in HIDDEN_FOLDERS]
        for name in names:
            item = Path(folder) / name
            if item.is_file():
                relative = item.relative_to(WORKSPACE)
                files.append(WorkspaceFileOut(path=relative.as_posix(), size=item.stat().st_size))
    return sorted(files, key=lambda file: file.path)


@router.get("/workspace/download")
def download_workspace_file(
    path: str = Query(min_length=1),
    user: User = Depends(get_current_user),
) -> FileResponse:
    target = _workspace_file(path)
    return FileResponse(
        target,
        filename=target.name,
        media_type="application/octet-stream",
    )


@router.get("/workspace/image")
def show_workspace_image(
    path: str = Query(min_length=1),
    user: User = Depends(get_current_user),
) -> FileResponse:
    """An image to show on the page. Other files are only offered as downloads."""
    target = _workspace_file(path)
    media_type = IMAGE_TYPES.get(target.suffix.lower())
    if media_type is None:
        raise HTTPException(status_code=415, detail="File is not a supported image")
    return FileResponse(
        target,
        media_type=media_type,
        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/workspace/preview", response_model=WorkspacePreviewOut)
def preview_workspace_file(
    path: str = Query(min_length=1),
    user: User = Depends(get_current_user),
) -> WorkspacePreviewOut:
    target = _workspace_file(path)
    try:
        text = target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=415, detail="File is not text")
    truncated = len(text) > 200_000
    return WorkspacePreviewOut(
        path=path,
        content=text[:200_000],
        truncated=truncated,
    )


@router.post("/workspace/upload", response_model=WorkspaceFileOut)
def upload_workspace_file(
    payload: WorkspaceUploadRequest,
    user: User = Depends(get_current_user),
) -> WorkspaceFileOut:
    cleaned = payload.path.strip().lstrip("/")
    if not cleaned or cleaned in {".", "/"}:
        raise HTTPException(status_code=400, detail="path is required")
    if cleaned == "AGENTS.md" or cleaned.endswith("/AGENTS.md") or cleaned == PLAN_FILENAME:
        raise HTTPException(
            status_code=400,
            detail="AGENTS.md and plan.md are managed by the harness",
        )
    if cleaned.endswith("/SKILL.md") or cleaned == "SKILL.md":
        raise HTTPException(
            status_code=400,
            detail="SKILL.md is managed by the harness",
        )
    target = (WORKSPACE / cleaned).resolve()
    if not target.is_relative_to(WORKSPACE):
        raise HTTPException(status_code=400, detail="path escapes workspace")
    if ".git" in target.relative_to(WORKSPACE).parts:
        raise HTTPException(status_code=400, detail="Cannot write into .git")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload.content, encoding="utf-8")
    return WorkspaceFileOut(path=target.relative_to(WORKSPACE).as_posix(), size=target.stat().st_size)


@router.delete("/workspace/files")
def delete_workspace_file(
    path: str = Query(min_length=1),
    user: User = Depends(get_current_user),
) -> dict:
    target = _workspace_file(path)
    relative = target.relative_to(WORKSPACE).as_posix()
    if relative == "AGENTS.md" or relative.endswith("/AGENTS.md") or relative == PLAN_FILENAME:
        raise HTTPException(
            status_code=400,
            detail="AGENTS.md and plan.md are managed by the harness",
        )
    if ".git" in target.relative_to(WORKSPACE).parts:
        raise HTTPException(status_code=400, detail="Cannot delete inside .git")
    target.unlink()
    return {"ok": True, "path": relative}


def _skill_out(name: str) -> SkillOut:
    normalized = normalize_skill_name(name)
    for item in discover_skills():
        if item["path"] == f"skills/{normalized}/SKILL.md":
            content = (WORKSPACE / item["path"]).read_text(encoding="utf-8")
            return SkillOut(**item, content=content)
    raise HTTPException(status_code=404, detail="Skill not found")


@router.get("/skills", response_model=list[SkillOut])
def list_workspace_skills(user: User = Depends(get_current_user)) -> list[SkillOut]:
    skills: list[SkillOut] = []
    for item in discover_skills():
        path = WORKSPACE / item["path"]
        content = path.read_text(encoding="utf-8") if path.is_file() else ""
        skills.append(SkillOut(**item, content=content))
    return skills


@router.post("/skills", response_model=SkillOut)
def create_workspace_skill(
    payload: SkillWriteRequest,
    user: User = Depends(get_current_user),
) -> SkillOut:
    result = write_skill(
        payload.name,
        payload.description,
        payload.instructions,
        overwrite=False,
    )
    if "Created" not in result:
        raise HTTPException(status_code=400, detail=result)
    return _skill_out(payload.name)


@router.put("/skills/{skill_name}", response_model=SkillOut)
def update_workspace_skill(
    skill_name: str,
    payload: SkillWriteRequest,
    user: User = Depends(get_current_user),
) -> SkillOut:
    result = write_skill(
        skill_name,
        payload.description,
        payload.instructions,
        overwrite=True,
    )
    if "Updated" not in result:
        raise HTTPException(status_code=400, detail=result)
    return _skill_out(skill_name)


@router.delete("/skills/{folder}")
def delete_workspace_skill(folder: str, user: User = Depends(get_current_user)) -> dict:
    result = remove_skill(folder)
    if not result.startswith("[skill] Deleted"):
        status = 404 if "does not exist" in result else 500
        raise HTTPException(status_code=status, detail=result.removeprefix("[skill] "))
    return {"ok": True}


@router.get("/models", response_model=list[ModelOut])
def list_models(user: User = Depends(get_current_user)) -> list[ModelOut]:
    return [ModelOut(id=model_id, **info) for model_id, info in MODELS.items()]


@router.get("/image-models", response_model=list[ModelOut])
def list_image_models(user: User = Depends(get_current_user)) -> list[ModelOut]:
    return [ModelOut(id=model_id, **info) for model_id, info in IMAGE_MODELS.items()]


@router.get("/settings", response_model=SettingsOut)
def get_settings(user: User = Depends(get_current_user)) -> SettingsOut:
    settings = repo.get_settings(user.id)
    return SettingsOut(
        model=settings.get("model") or MODEL,
        image_model=settings["image_model"],
        browser_mode=settings["browser_mode"],
        step_budget=settings.get("step_budget") or STEP_BUDGET,
        context_limit=COMPACTION_THRESHOLD,
    )


@router.put("/settings", response_model=SettingsOut)
def put_settings(
    payload: SettingsUpdate, user: User = Depends(get_current_user)
) -> SettingsOut:
    # A saved model that has since left the list stays usable until it is changed.
    current = repo.get_settings(user.id)
    if payload.model not in MODELS and payload.model != current["model"]:
        raise HTTPException(status_code=400, detail="Unknown model. Pick one from the list.")
    if payload.image_model not in {None, *IMAGE_MODELS, current["image_model"]}:
        raise HTTPException(
            status_code=400, detail="Unknown image model. Pick one from the list."
        )
    settings = repo.put_settings(
        user.id, payload.model, payload.step_budget, payload.image_model, payload.browser_mode
    )
    return SettingsOut(**settings, context_limit=COMPACTION_THRESHOLD)
