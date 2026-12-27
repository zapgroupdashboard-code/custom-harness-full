"""Pydantic request and response models."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class UserOut(BaseModel):
    username: str


class ConversationCreate(BaseModel):
    title: str | None = None


class ConversationRename(BaseModel):
    title: str


class ConversationOut(BaseModel):
    id: str
    title: str
    model: str
    status: str
    created_at: datetime
    updated_at: datetime


class ToolRunOut(BaseModel):
    call_id: str
    name: str
    arguments: dict[str, Any] | None = None
    result: str
    duration_ms: int


class MessageOut(BaseModel):
    role: str
    content: str
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]
    tool_runs: list[ToolRunOut]
    context_tokens: int = 0
    context_limit: int = 0
    context_estimated: bool = True
    running: bool = False


class SendMessageRequest(BaseModel):
    content: str = Field(min_length=1)


class SettingsOut(BaseModel):
    model: str
    image_model: str
    browser_mode: str
    step_budget: int
    context_limit: int = 0


class BrowserOut(BaseModel):
    """Whether the chat's full browser is open, and the password of its screen."""

    live: bool
    password: str = ""


class ModelOut(BaseModel):
    id: str
    name: str
    provider: str
    description: str
    cost: str


class McpToolOut(BaseModel):
    name: str
    description: str


class McpServerOut(BaseModel):
    id: int
    name: str
    kind: str
    target: str
    secret_names: list[str]
    enabled: bool
    status: str
    error: str
    tools: list[McpToolOut]


class McpServerCreate(BaseModel):
    name: str = Field(max_length=100)
    kind: str
    target: str = Field(max_length=4000)
    secrets: dict[str, str] = Field(default_factory=dict, max_length=50)


class McpServerUpdate(BaseModel):
    enabled: bool


class SettingsUpdate(BaseModel):
    model: str
    image_model: str | None = None
    browser_mode: Literal["headless", "full"] | None = None
    step_budget: int = Field(ge=1, le=200)


class HealthOut(BaseModel):
    ok: bool
    docker: bool
    openrouter_key: bool
    tavily_key: bool


class EndSessionOut(BaseModel):
    status: str
    message: str


class WorkspaceFileOut(BaseModel):
    path: str
    size: int


class WorkspacePreviewOut(BaseModel):
    path: str
    content: str
    truncated: bool = False


class WorkspaceUploadRequest(BaseModel):
    path: str = Field(min_length=1)
    content: str


class SkillOut(BaseModel):
    name: str
    description: str
    path: str
    content: str = ""


class SkillWriteRequest(BaseModel):
    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    instructions: str = Field(min_length=1)
