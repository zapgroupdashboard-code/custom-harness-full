"""In-memory live AgentSession objects, per-conversation locks, sandbox idle."""

from __future__ import annotations

import asyncio
import os
import time

from dotenv import load_dotenv
from openrouter import OpenRouter

from backend.harness.core.session import AgentSession
from backend.harness.db import repo
from backend.harness.sandbox import Sandbox


load_dotenv()

_client: OpenRouter | None = None
_sessions: dict[str, AgentSession] = {}
_locks: dict[str, asyncio.Lock] = {}
_last_used: dict[str, float] = {}


def get_client() -> OpenRouter:
    global _client
    if _client is None:
        _client = OpenRouter(api_key=os.environ.get("OPENROUTER_API_KEY", ""))
    return _client


def conversation_lock(conversation_id: str) -> asyncio.Lock:
    lock = _locks.get(conversation_id)
    if lock is None:
        lock = asyncio.Lock()
        _locks[conversation_id] = lock
    return lock


def peek_live_session(conversation_id: str) -> AgentSession | None:
    return _sessions.get(conversation_id)


def request_cancel(conversation_id: str) -> bool:
    live = _sessions.get(conversation_id)
    if live is None:
        return False
    live.request_cancel()
    return True


def get_live_session(conversation_id: str, user_id: int) -> AgentSession:
    live = _sessions.get(conversation_id)
    settings = repo.get_settings(user_id)
    if live is None:
        history = repo.load_messages(conversation_id)
        live = AgentSession(
            sandbox=None,
            client=get_client(),
            history=history or None,
            model=settings["model"],
            step_budget=settings["step_budget"],
            conversation_id=conversation_id,
        )
        _sessions[conversation_id] = live
    else:
        live.model = settings["model"]
        live.step_budget = settings["step_budget"]
    _last_used[conversation_id] = time.time()
    return live


def drop_live_session(conversation_id: str) -> None:
    live = _sessions.pop(conversation_id, None)
    _locks.pop(conversation_id, None)
    _last_used.pop(conversation_id, None)
    if live is not None:
        live.stop_sandbox()


def stop_all_sandboxes() -> None:
    for conversation_id in list(_sessions):
        drop_live_session(conversation_id)


def reap_idle_sandboxes(idle_seconds: int) -> None:
    now = time.time()
    for conversation_id, last in list(_last_used.items()):
        if now - last >= idle_seconds:
            live = _sessions.get(conversation_id)
            if live is not None:
                live.stop_sandbox()


def cleanup_orphans() -> None:
    try:
        Sandbox.cleanup_orphans()
    except Exception:
        # Docker may be unavailable in some environments; health reports it.
        pass
