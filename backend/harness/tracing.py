"""Send traces of the agent's work to Arize AX (https://app.arize.com).

One trace per turn: the turn (AGENT) holds its model calls (LLM) and tool calls
(TOOL), and a subagent's calls are inside its spawn_subagent tool call. Traces of
one chat share a session id. Shutdown sends whatever is still waiting.

Off until setup() finds ARIZE_SPACE_ID and ARIZE_API_KEY. Traces contain the
messages, tool arguments and results. OPENINFERENCE_HIDE_INPUTS=true and
OPENINFERENCE_HIDE_OUTPUTS=true leave the text out.

Problems here are logged and never reach the agent.
"""

from __future__ import annotations

import json
import logging
import os
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from backend.harness.core.events import Event

logger = logging.getLogger("harness.tracing")

DEFAULT_PROJECT = "custom-harness"
FLUSH_TIMEOUT_MS = 5000

# How tools report a failure in their result, e.g. "[browser error] ...".
_TOOL_ERROR = re.compile(r"error: |\[error\]|\[\w+ error\]|\[bash exit \d+\]|\[policy\]")

_provider = None
_tracer = None


def setup() -> bool:
    """Turn tracing on if the Arize keys are set. Call after load_dotenv()."""
    global _provider, _tracer
    if _tracer is not None:
        return True
    space_id = os.environ.get("ARIZE_SPACE_ID", "").strip()
    api_key = os.environ.get("ARIZE_API_KEY", "").strip()
    if not space_id or not api_key:
        return False
    try:
        from arize.otel import Transport, register
        from openinference.instrumentation import OITracer, TraceConfig

        _provider = register(
            space_id=space_id,
            api_key=api_key,
            project_name=os.environ.get("ARIZE_PROJECT_NAME") or DEFAULT_PROJECT,
            transport=Transport.HTTP,  # passes company proxies more often than gRPC
            # ChromaDB also uses OpenTelemetry. Keep its spans out.
            set_global_tracer_provider=False,
            verbose=False,
        )
        _tracer = OITracer(_provider.get_tracer("harness"), config=TraceConfig())
    except Exception:
        logger.exception("Arize tracing could not start")
        _provider = _tracer = None
        return False
    print("[Tracing to Arize is on]", flush=True)
    return True


def flush() -> None:
    """Send the traces that are still waiting. Call before the program ends."""
    if _provider is not None:
        _provider.force_flush(FLUSH_TIMEOUT_MS)


def turn(
    name: str, text: str, session_id: str | None, events: Iterator[Event]
) -> Iterator[Event]:
    """Pass on the events of a turn, and trace it."""
    with session(session_id), _span(name, "AGENT", {"input.value": text}) as span:
        for event in events:
            if event.type == "assistant_message":
                _set(span, {"output.value": event.content or ""})
            elif event.type == "error":
                _fail(span, event.message or "")
            yield event


@contextmanager
def task(name: str, session_id: str | None) -> Iterator[None]:
    """Group the model calls made in this block, which is not a chat turn."""
    with session(session_id), _span(name, "CHAIN", {}):
        yield


@contextmanager
def session(session_id: str | None) -> Iterator[None]:
    if _tracer is None or not session_id:
        yield
        return
    from openinference.instrumentation import using_session

    with using_session(session_id):
        yield


def chat(client, name: str, **request: Any):
    """client.chat.send(**request), traced under this name."""
    with _span(name, "LLM", lambda: _request_attributes(request)) as span:
        response = client.chat.send(**request)
        _set(span, lambda: _response_attributes(response))
        return response


def tool(name: str, arguments: dict, call: Callable[[], str]) -> str:
    """Run a tool call, traced."""

    def attributes() -> dict:
        text = json.dumps(arguments, ensure_ascii=False, default=str)
        return {
            "tool.name": name,
            "input.value": text,
            "input.mime_type": "application/json",
        }

    with _span(name, "TOOL", attributes) as span:
        result = call()
        _set(span, {"output.value": result})
        if _TOOL_ERROR.match(result):
            _fail(span, result[:300])
        return result


@contextmanager
def _span(name: str, kind: str, attributes: dict | Callable[[], dict]) -> Iterator[Any]:
    if _tracer is None:
        yield None
        return
    # Exceptions from the block are recorded on the span and carry on.
    with _tracer.start_as_current_span(
        name, attributes={"openinference.span.kind": kind}
    ) as span:
        _set(span, attributes)
        yield span
        if span.status.is_unset:
            from opentelemetry.trace import StatusCode

            span.set_status(StatusCode.OK)


def _set(span, attributes: dict | Callable[[], dict]) -> None:
    if span is None:
        return
    try:
        span.set_attributes(attributes() if callable(attributes) else attributes)
    except Exception:
        logger.exception("Could not describe a call for Arize")


def _fail(span, message: str) -> None:
    if span is None:
        return
    from opentelemetry.trace import StatusCode

    span.set_status(StatusCode.ERROR, message)


def _request_attributes(request: dict) -> dict:
    messages = [_as_dict(message) for message in request["messages"]]
    attributes = {
        "llm.model_name": request["model"],
        "input.value": _last_text(messages),
        **_message_attributes("llm.input_messages", messages),
    }
    for i, schema in enumerate(request.get("tools") or []):
        attributes[f"llm.tools.{i}.tool.json_schema"] = json.dumps(schema, ensure_ascii=False)
    return attributes


def _response_attributes(response) -> dict:
    message = _as_dict(response.choices[0].message)
    calls = message.get("tool_calls") or []
    attributes = {
        "output.value": _text(message.get("content"))
        or ", ".join(call["function"]["name"] for call in calls),
        **_message_attributes("llm.output_messages", [message]),
    }
    usage = response.usage
    if usage:
        details = getattr(usage, "prompt_tokens_details", None)
        numbers = {
            "llm.token_count.prompt": getattr(usage, "prompt_tokens", None),
            "llm.token_count.completion": getattr(usage, "completion_tokens", None),
            "llm.token_count.total": getattr(usage, "total_tokens", None),
            "llm.token_count.prompt_details.cache_read": getattr(details, "cached_tokens", None),
            "llm.cost.total": getattr(usage, "cost", None),
        }
        # OpenRouter marks missing numbers with its own "unset" object.
        attributes |= {k: v for k, v in numbers.items() if isinstance(v, (int, float))}
    return attributes


def _message_attributes(prefix: str, messages: list[dict]) -> dict:
    attributes = {}
    for i, message in enumerate(messages):
        key = f"{prefix}.{i}.message"
        attributes[f"{key}.role"] = message.get("role") or "assistant"
        if text := _text(message.get("content")):
            attributes[f"{key}.content"] = text
        if message.get("tool_call_id"):
            attributes[f"{key}.tool_call_id"] = message["tool_call_id"]
        for j, call in enumerate(message.get("tool_calls") or []):
            call_key = f"{key}.tool_calls.{j}.tool_call"
            attributes[f"{call_key}.id"] = call.get("id") or ""
            attributes[f"{call_key}.function.name"] = call["function"]["name"]
            attributes[f"{call_key}.function.arguments"] = call["function"]["arguments"]
    return attributes


def _as_dict(message) -> dict:
    # Imported here because the core package imports modules that use this one.
    from backend.harness.core.messages import serialize_message

    return message if isinstance(message, dict) else serialize_message(message)


def _text(content) -> str:
    if not content:
        return ""
    if isinstance(content, str):
        return content
    return json.dumps(content, ensure_ascii=False, default=str)


def _last_text(messages: list[dict]) -> str:
    return _text(messages[-1].get("content")) if messages else ""
