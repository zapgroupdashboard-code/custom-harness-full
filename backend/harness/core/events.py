"""JSON-serialisable events emitted by AgentSession during a turn."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Event:
    """One event from a user turn.

    `type` matches the names in docs/ui-plan.md. Extra types (`notice`,
    `compaction`) are used by the CLI and ignored by the web UI.
    """

    type: str
    turn_id: str | None = None
    step: int | None = None
    call_id: str | None = None
    name: str | None = None
    args: dict[str, Any] | None = None
    result: str | None = None
    duration_ms: int | None = None
    steps: int | None = None
    content: str | None = None
    message: str | None = None
    steps_used: int | None = None
    prompt_tokens: int | None = None
    context_limit: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        extra = data.pop("extra") or {}
        payload = {key: value for key, value in data.items() if value is not None}
        payload.update(extra)
        return payload
