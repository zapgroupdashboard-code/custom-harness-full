"""Convert mixed dict / SDK message objects into plain dicts."""

from __future__ import annotations

from typing import Any


def _get(obj: Any, field: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(field, default)
    return getattr(obj, field, default)


def serialize_tool_calls(tool_calls: Any) -> list[dict] | None:
    if not tool_calls:
        return None
    serialized = []
    for call in tool_calls:
        function = _get(call, "function", {}) or {}
        serialized.append({
            "id": _get(call, "id", ""),
            "type": _get(call, "type", "function") or "function",
            "function": {
                "name": _get(function, "name", ""),
                "arguments": _get(function, "arguments", "") or "",
            },
        })
    return serialized


def serialize_message(message: Any) -> dict:
    """Return a JSON-serialisable message dict the model API accepts."""
    if isinstance(message, dict):
        data = dict(message)
        if data.get("tool_calls"):
            data["tool_calls"] = serialize_tool_calls(data["tool_calls"])
        return data

    if hasattr(message, "model_dump"):
        data = message.model_dump(exclude_none=True)
        role = data.get("role") or "assistant"
        result: dict[str, Any] = {"role": role, "content": data.get("content") or ""}
        tool_calls = serialize_tool_calls(data.get("tool_calls") or getattr(message, "tool_calls", None))
        if tool_calls:
            result["tool_calls"] = tool_calls
        if data.get("tool_call_id"):
            result["tool_call_id"] = data["tool_call_id"]
        return result

    result = {
        "role": _get(message, "role", "assistant") or "assistant",
        "content": _get(message, "content", "") or "",
    }
    tool_calls = serialize_tool_calls(_get(message, "tool_calls"))
    if tool_calls:
        result["tool_calls"] = tool_calls
    tool_call_id = _get(message, "tool_call_id")
    if tool_call_id:
        result["tool_call_id"] = tool_call_id
    return result


def serialize_messages(messages: list) -> list[dict]:
    return [serialize_message(message) for message in messages]
