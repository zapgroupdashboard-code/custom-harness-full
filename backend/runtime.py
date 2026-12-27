"""In-memory live AgentSession objects, per-conversation locks, and closing unused ones."""

from __future__ import annotations

import asyncio
import os
import time

from dotenv import load_dotenv
from openrouter import OpenRouter

from backend.harness.config import (
    SANDBOX_IDLE_TIMEOUT_SEC,
    SESSION_CHECK_INTERVAL_SEC,
    UI_CLOSED_TIMEOUT_SEC,
)
from backend.harness.core.session import AgentSession
from backend.harness import mcp_client
from backend.harness.db import repo
from backend.harness.sandbox import Sandbox


load_dotenv()

_client: OpenRouter | None = None
_sessions: dict[str, AgentSession] = {}
_locks: dict[str, asyncio.Lock] = {}
_last_used: dict[str, float] = {}
_owners: dict[str, int] = {}
# When each user's page last checked in, by user id.
_last_presence: dict[int, float] = {}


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


def is_running(conversation_id: str) -> bool:
    """True while the agent is working on a turn in this conversation."""
    lock = _locks.get(conversation_id)
    return lock is not None and lock.locked()


def mark_used(conversation_id: str) -> None:
    if conversation_id in _sessions:
        _last_used[conversation_id] = time.time()


def note_presence(user_id: int) -> None:
    """Record that this user has the page open right now."""
    _last_presence[user_id] = time.time()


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
            image_model=settings["image_model"],
            browser_mode=settings["browser_mode"],
            step_budget=settings["step_budget"],
            conversation_id=conversation_id,
            mcp=mcp_client.UserMcpTools(
                user_id, lambda: repo.list_mcp_servers(user_id, enabled_only=True)
            ),
        )
        _sessions[conversation_id] = live
    else:
        live.model = settings["model"]
        live.image_model = settings["image_model"]
        live.browser_mode = settings["browser_mode"]
        live.step_budget = settings["step_budget"]
    _owners[conversation_id] = user_id
    _last_presence.setdefault(user_id, time.time())
    mark_used(conversation_id)
    return live


def drop_live_session(conversation_id: str) -> None:
    live = _forget_session(conversation_id)
    if live is not None:
        live.request_cancel()
        live.stop_sandbox()


def _forget_session(conversation_id: str) -> AgentSession | None:
    _locks.pop(conversation_id, None)
    _last_used.pop(conversation_id, None)
    _owners.pop(conversation_id, None)
    return _sessions.pop(conversation_id, None)


def stop_all_sandboxes() -> None:
    for conversation_id in list(_sessions):
        drop_live_session(conversation_id)


def _page_closed(user_id: int, now: float) -> bool:
    return now - _last_presence.get(user_id, 0) >= UI_CLOSED_TIMEOUT_SEC


def _close_unused_mcp(now: float) -> None:
    """Same rules as for sessions, but MCP connections belong to a user, not a chat."""
    working = {owner for chat, owner in _owners.items() if is_running(chat)}
    for user_id, last_used in mcp_client.connected_users().items():
        idle = now - last_used >= SANDBOX_IDLE_TIMEOUT_SEC
        if user_id not in working and (_page_closed(user_id, now) or idle):
            mcp_client.disconnect_user(user_id)


async def close_unused_sessions() -> list[str]:
    """Close sessions nobody needs, and return their conversation ids.

    A session is closed when the agent is not working and either the user has
    no page open or the chat has been idle too long. The chat itself is in the
    database; the next message loads it into a new session and sandbox.
    """
    now = time.time()
    _close_unused_mcp(now)
    closing: dict[str, AgentSession] = {}
    for conversation_id in list(_sessions):
        if is_running(conversation_id):
            continue
        page_closed = _page_closed(_owners.get(conversation_id, -1), now)
        idle = now - _last_used.get(conversation_id, 0) >= SANDBOX_IDLE_TIMEOUT_SEC
        if page_closed or idle:
            # Forget it before the slow part, so a message that arrives now
            # gets a new session instead of one with a dying sandbox.
            live = _forget_session(conversation_id)
            if live is not None:
                closing[conversation_id] = live
    results = await asyncio.gather(
        *(asyncio.to_thread(live.stop_sandbox) for live in closing.values()),
        return_exceptions=True,
    )
    for conversation_id, result in zip(closing, results):
        print(f"[session {conversation_id[:8]} closed: {result or 'unused'}]", flush=True)
    return list(closing)


async def watch_sessions() -> None:
    """Close unused sessions, forever."""
    last_check = time.time()
    while True:
        await asyncio.sleep(SESSION_CHECK_INTERVAL_SEC)
        now = time.time()
        if now - last_check > SESSION_CHECK_INTERVAL_SEC + 60:
            # The computer was asleep. Give open pages time to check in again.
            for user_id in _last_presence:
                _last_presence[user_id] = now
        last_check = now
        await close_unused_sessions()


def cleanup_orphans() -> None:
    try:
        Sandbox.cleanup_orphans()
    except Exception:
        # Docker may be unavailable in some environments; health reports it.
        pass
