"""Live view of the agent's full browser: its VNC screen, passed over a WebSocket."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect

from backend.auth import get_current_user, get_websocket_user
from backend.harness.db import repo
from backend.harness.db.models import User
from backend.runtime import mark_used, peek_live_session
from backend.schemas import BrowserOut


router = APIRouter(prefix="/api", tags=["browser"])


def _sandbox(conversation_id: str, user: User):
    if repo.get_conversation(conversation_id, user.id) is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    live = peek_live_session(conversation_id)
    return live.sandbox if live is not None else None


@router.get("/conversations/{conversation_id}/browser", response_model=BrowserOut)
def browser_status(
    conversation_id: str, user: User = Depends(get_current_user)
) -> BrowserOut:
    sandbox = _sandbox(conversation_id, user)
    if sandbox is None or sandbox.vnc_address() is None:
        return BrowserOut(live=False)
    return BrowserOut(live=True, password=sandbox.vnc_password)


@router.websocket("/conversations/{conversation_id}/browser/screen")
async def browser_screen(websocket: WebSocket, conversation_id: str) -> None:
    try:
        user = await asyncio.to_thread(get_websocket_user, websocket)
        sandbox = await asyncio.to_thread(_sandbox, conversation_id, user)
    except HTTPException:
        await websocket.close(code=1008)
        return
    address = await asyncio.to_thread(sandbox.vnc_address) if sandbox is not None else None
    if address is None:
        await websocket.close(code=1011)
        return
    try:
        reader, writer = await asyncio.open_connection(*address)
    except OSError:
        await websocket.close(code=1011)
        return
    await websocket.accept()

    async def to_page() -> None:
        while data := await reader.read(65536):
            await websocket.send_bytes(data)

    async def to_screen() -> None:
        while True:
            writer.write(await websocket.receive_bytes())
            await writer.drain()
            # Someone is watching or signing in, so the chat is not idle.
            mark_used(conversation_id)

    tasks = [asyncio.create_task(to_page()), asyncio.create_task(to_screen())]
    try:
        ended, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in ended:
            task.exception()  # a closed connection is the normal way to end
    finally:
        for task in tasks:
            task.cancel()
        writer.close()
        try:
            await websocket.close()
        except (RuntimeError, WebSocketDisconnect):
            pass  # the page closed it first
