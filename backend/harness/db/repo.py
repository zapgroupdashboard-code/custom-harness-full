"""Save and load conversations, messages, users, and settings."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from backend.harness.config import BROWSER_MODE, IMAGE_MODEL, MODEL, STEP_BUDGET
from backend.harness.core.messages import serialize_message
from backend.harness.db.engine import get_session
from backend.harness.mcp_client import McpServer
from backend.harness.db.models import (
    AuthSession,
    Conversation,
    McpServerRow,
    Message,
    ToolRun,
    User,
    UserSettings,
    utcnow,
)


def _session(db: Session | None) -> tuple[Session, bool]:
    if db is not None:
        return db, False
    return get_session(), True


def _close(db: Session, owned: bool) -> None:
    if owned:
        db.close()


def truncate_title(text: str, limit: int = 60) -> str:
    cleaned = " ".join(text.split())
    if len(cleaned) <= limit:
        return cleaned or "New chat"
    return cleaned[: limit - 1] + "…"


def create_user(username: str, password_hash: str, db: Session | None = None) -> User:
    session, owned = _session(db)
    try:
        user = User(
            username=username.strip().lower(),
            password_hash=password_hash,
            is_active=True,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
        return user
    finally:
        _close(session, owned)


def get_user_by_username(username: str, db: Session | None = None) -> User | None:
    session, owned = _session(db)
    try:
        return session.scalar(
            select(User).where(User.username == username.strip().lower())
        )
    finally:
        _close(session, owned)


def get_user_by_id(user_id: int, db: Session | None = None) -> User | None:
    session, owned = _session(db)
    try:
        return session.get(User, user_id)
    finally:
        _close(session, owned)


def get_or_create_cli_user(db: Session | None = None) -> User:
    """CLI conversations belong to a local `cli` user that cannot log in."""
    session, owned = _session(db)
    try:
        user = session.scalar(select(User).where(User.username == "cli"))
        if user is None:
            user = User(
                username="cli",
                password_hash="!",  # unusable hash; CLI does not log in
                is_active=False,
            )
            session.add(user)
            session.commit()
            session.refresh(user)
        return user
    finally:
        _close(session, owned)


def create_conversation(
    user_id: int,
    model: str | None = None,
    title: str = "New chat",
    db: Session | None = None,
) -> Conversation:
    session, owned = _session(db)
    try:
        conversation = Conversation(
            id=str(uuid.uuid4()),
            user_id=user_id,
            title=title,
            model=model or MODEL,
            status="active",
        )
        session.add(conversation)
        session.commit()
        session.refresh(conversation)
        return conversation
    finally:
        _close(session, owned)


def list_conversations(user_id: int, db: Session | None = None) -> list[Conversation]:
    session, owned = _session(db)
    try:
        rows = session.scalars(
            select(Conversation)
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.updated_at.desc())
        ).all()
        return list(rows)
    finally:
        _close(session, owned)


def get_conversation(
    conversation_id: str, user_id: int, db: Session | None = None
) -> Conversation | None:
    session, owned = _session(db)
    try:
        return session.scalar(
            select(Conversation)
            .options(
                selectinload(Conversation.messages),
                selectinload(Conversation.tool_runs),
            )
            .where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
    finally:
        _close(session, owned)


def load_messages(conversation_id: str, db: Session | None = None) -> list[dict]:
    session, owned = _session(db)
    try:
        rows = session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.seq)
        ).all()
        messages = []
        for row in rows:
            item: dict = {"role": row.role, "content": row.content or ""}
            if row.tool_calls:
                item["tool_calls"] = row.tool_calls
            if row.tool_call_id:
                item["tool_call_id"] = row.tool_call_id
            messages.append(item)
        return messages
    finally:
        _close(session, owned)


def append_messages(
    conversation_id: str, messages: list[dict], db: Session | None = None
) -> None:
    session, owned = _session(db)
    try:
        last_seq = session.scalar(
            select(Message.seq)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.seq.desc())
        )
        seq = 0 if last_seq is None else last_seq + 1
        for raw in messages:
            message = serialize_message(raw)
            session.add(
                Message(
                    conversation_id=conversation_id,
                    seq=seq,
                    role=message.get("role") or "assistant",
                    content=message.get("content") or "",
                    tool_calls=message.get("tool_calls"),
                    tool_call_id=message.get("tool_call_id"),
                )
            )
            seq += 1
        conversation = session.get(Conversation, conversation_id)
        if conversation is not None:
            conversation.updated_at = utcnow()
        session.commit()
    finally:
        _close(session, owned)


def replace_messages(
    conversation_id: str, messages: list[dict], db: Session | None = None
) -> None:
    """Rewrite stored history after a finished turn (handles compaction)."""
    session, owned = _session(db)
    try:
        session.execute(delete(Message).where(Message.conversation_id == conversation_id))
        for seq, raw in enumerate(messages):
            message = serialize_message(raw)
            session.add(
                Message(
                    conversation_id=conversation_id,
                    seq=seq,
                    role=message.get("role") or "assistant",
                    content=message.get("content") or "",
                    tool_calls=message.get("tool_calls"),
                    tool_call_id=message.get("tool_call_id"),
                )
            )
        conversation = session.get(Conversation, conversation_id)
        if conversation is not None:
            conversation.updated_at = utcnow()
        session.commit()
    finally:
        _close(session, owned)


def record_tool_run(
    conversation_id: str,
    call_id: str,
    name: str,
    arguments: dict | None,
    result: str,
    duration_ms: int,
    db: Session | None = None,
) -> None:
    session, owned = _session(db)
    try:
        session.add(
            ToolRun(
                conversation_id=conversation_id,
                call_id=call_id,
                name=name,
                arguments=arguments,
                result=result,
                duration_ms=duration_ms,
            )
        )
        session.commit()
    finally:
        _close(session, owned)


def rename_conversation(
    conversation_id: str, user_id: int, title: str, db: Session | None = None
) -> Conversation | None:
    session, owned = _session(db)
    try:
        conversation = session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
        if conversation is None:
            return None
        conversation.title = title.strip() or conversation.title
        conversation.updated_at = utcnow()
        session.commit()
        session.refresh(conversation)
        return conversation
    finally:
        _close(session, owned)


def delete_conversation(
    conversation_id: str, user_id: int, db: Session | None = None
) -> bool:
    session, owned = _session(db)
    try:
        conversation = session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
        if conversation is None:
            return False
        session.delete(conversation)
        session.commit()
        return True
    finally:
        _close(session, owned)


def mark_ended(
    conversation_id: str, user_id: int, db: Session | None = None
) -> Conversation | None:
    session, owned = _session(db)
    try:
        conversation = session.scalar(
            select(Conversation).where(
                Conversation.id == conversation_id,
                Conversation.user_id == user_id,
            )
        )
        if conversation is None:
            return None
        conversation.status = "ended"
        conversation.updated_at = utcnow()
        session.commit()
        session.refresh(conversation)
        return conversation
    finally:
        _close(session, owned)


def clear_conversation(conversation_id: str, db: Session | None = None) -> None:
    """Delete a chat's messages and tool runs, but keep the chat itself.

    A title made from a message goes too, so the next message names the chat.
    A title the user typed stays.
    """
    session, owned = _session(db)
    try:
        conversation = session.get(Conversation, conversation_id)
        if conversation is None:
            return
        asked = {truncate_title(m.content) for m in conversation.messages if m.role == "user"}
        if conversation.title in asked:
            conversation.title = "New chat"
        session.execute(delete(Message).where(Message.conversation_id == conversation_id))
        session.execute(delete(ToolRun).where(ToolRun.conversation_id == conversation_id))
        conversation.status = "active"
        conversation.updated_at = utcnow()
        session.commit()
    finally:
        _close(session, owned)


def set_title_if_default(
    conversation_id: str, user_text: str, db: Session | None = None
) -> None:
    session, owned = _session(db)
    try:
        conversation = session.get(Conversation, conversation_id)
        if conversation is None:
            return
        if conversation.title in {"", "New chat"}:
            conversation.title = truncate_title(user_text)
            conversation.updated_at = utcnow()
            session.commit()
    finally:
        _close(session, owned)


def get_settings(user_id: int, db: Session | None = None) -> dict:
    session, owned = _session(db)
    try:
        row = session.get(UserSettings, user_id)
        if row is None:
            return {
                "model": MODEL,
                "image_model": IMAGE_MODEL,
                "browser_mode": BROWSER_MODE,
                "step_budget": STEP_BUDGET,
            }
        return _settings(row)
    finally:
        _close(session, owned)


def _settings(row: UserSettings) -> dict:
    return {
        "model": row.model,
        "image_model": row.image_model or IMAGE_MODEL,
        "browser_mode": row.browser_mode or BROWSER_MODE,
        "step_budget": row.step_budget,
    }


def put_settings(
    user_id: int,
    model: str,
    step_budget: int,
    image_model: str | None = None,
    browser_mode: str | None = None,
    db: Session | None = None,
) -> dict:
    """Save the settings. Without an image_model or browser_mode, the saved one stays."""
    session, owned = _session(db)
    try:
        row = session.get(UserSettings, user_id)
        if row is None:
            row = UserSettings(user_id=user_id, model=model, step_budget=step_budget)
            session.add(row)
        else:
            row.model = model
            row.step_budget = step_budget
        if image_model is not None:
            row.image_model = image_model
        if browser_mode is not None:
            row.browser_mode = browser_mode
        session.commit()
        return _settings(row)
    finally:
        _close(session, owned)


def _mcp_server(row: McpServerRow) -> McpServer:
    return McpServer(
        id=row.id,
        user_id=row.user_id,
        name=row.name,
        kind=row.kind,
        target=row.target,
        secrets=dict(row.secrets),
        enabled=row.enabled,
    )


def list_mcp_servers(user_id: int, *, enabled_only: bool = False) -> list[McpServer]:
    with get_session() as session:
        query = select(McpServerRow).where(McpServerRow.user_id == user_id)
        if enabled_only:
            query = query.where(McpServerRow.enabled)
        return [_mcp_server(row) for row in session.scalars(query.order_by(McpServerRow.id))]


def add_mcp_server(
    user_id: int, name: str, kind: str, target: str, secrets: dict[str, str]
) -> McpServer | None:
    """Save a new server, turned on. Returns None if the name is taken."""
    with get_session() as session:
        row = McpServerRow(
            user_id=user_id, name=name, kind=kind, target=target, secrets=secrets, enabled=True
        )
        session.add(row)
        try:
            session.commit()
        except IntegrityError:
            return None
        return _mcp_server(row)


def set_mcp_server_enabled(server_id: int, user_id: int, enabled: bool) -> McpServer | None:
    with get_session() as session:
        row = session.get(McpServerRow, server_id)
        if row is None or row.user_id != user_id:
            return None
        row.enabled = enabled
        session.commit()
        return _mcp_server(row)


def delete_mcp_server(server_id: int, user_id: int) -> bool:
    with get_session() as session:
        row = session.get(McpServerRow, server_id)
        if row is None or row.user_id != user_id:
            return False
        session.delete(row)
        session.commit()
        return True


def insert_auth_session(
    id_hash: str,
    user_id: int,
    expires_at: datetime,
    ip: str | None,
    user_agent: str | None,
    db: Session | None = None,
) -> None:
    session, owned = _session(db)
    try:
        now = datetime.now(timezone.utc)
        session.add(
            AuthSession(
                id_hash=id_hash,
                user_id=user_id,
                created_at=now,
                last_seen_at=now,
                expires_at=expires_at,
                ip=ip,
                user_agent=user_agent,
            )
        )
        session.commit()
    finally:
        _close(session, owned)


def get_auth_session(id_hash: str, db: Session | None = None) -> AuthSession | None:
    session, owned = _session(db)
    try:
        return session.scalar(
            select(AuthSession)
            .options(selectinload(AuthSession.user))
            .where(AuthSession.id_hash == id_hash)
        )
    finally:
        _close(session, owned)


def touch_auth_session(id_hash: str, db: Session | None = None) -> None:
    session, owned = _session(db)
    try:
        row = session.get(AuthSession, id_hash)
        if row is not None:
            row.last_seen_at = datetime.now(timezone.utc)
            session.commit()
    finally:
        _close(session, owned)


def delete_auth_session(id_hash: str, db: Session | None = None) -> None:
    session, owned = _session(db)
    try:
        row = session.get(AuthSession, id_hash)
        if row is not None:
            session.delete(row)
            session.commit()
    finally:
        _close(session, owned)


def delete_user_sessions(
    user_id: int, except_hash: str | None = None, db: Session | None = None
) -> None:
    session, owned = _session(db)
    try:
        stmt = delete(AuthSession).where(AuthSession.user_id == user_id)
        if except_hash is not None:
            stmt = stmt.where(AuthSession.id_hash != except_hash)
        session.execute(stmt)
        session.commit()
    finally:
        _close(session, owned)


def delete_expired_sessions(db: Session | None = None) -> None:
    session, owned = _session(db)
    try:
        now = datetime.now(timezone.utc)
        session.execute(delete(AuthSession).where(AuthSession.expires_at < now))
        session.commit()
    finally:
        _close(session, owned)


def update_password(
    user_id: int, password_hash: str, db: Session | None = None
) -> None:
    session, owned = _session(db)
    try:
        user = session.get(User, user_id)
        if user is None:
            return
        user.password_hash = password_hash
        user.password_changed_at = datetime.now(timezone.utc)
        session.commit()
    finally:
        _close(session, owned)
