"""Run agent turns in the background, so closing the page does not cut them off."""

from __future__ import annotations

import asyncio

from backend.harness.config import RALPH_CONTINUATION_PROMPT
from backend.harness.db import repo
from backend.runtime import conversation_lock, get_live_session, mark_used

COMPACT_COMMAND = "/compact"
RALPH_COMMAND = "/ralph"

# asyncio only keeps weak references to tasks; hold them until they finish.
_tasks: set[asyncio.Task] = set()


async def start_turn(conversation_id: str, user_id: int, content: str) -> asyncio.Queue:
    """Start a turn and return a queue of its events, ending with None.

    The turn runs to the end and is saved even if nobody reads the queue.
    Call it right after checking is_running, with no await in between.
    """
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    lock = conversation_lock(conversation_id)
    await lock.acquire()  # free, so this does not wait

    def emit(event: dict) -> None:
        loop.call_soon_threadsafe(queue.put_nowait, event)

    async def run() -> None:
        try:
            live = get_live_session(conversation_id, user_id)
            # One thread for the whole turn: the sandbox is stored in a
            # context variable, which would be lost between threads.
            await asyncio.to_thread(_run_turn, live, conversation_id, content, emit)
        except Exception as e:
            queue.put_nowait({"type": "error", "message": str(e)})
            queue.put_nowait({"type": "turn_finished", "steps_used": 0})
        finally:
            mark_used(conversation_id)
            lock.release()
            queue.put_nowait(None)

    task = asyncio.create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return queue


def _run_compact(live, conversation_id: str, emit) -> None:
    """Handle /compact: summarize older messages instead of asking the agent."""
    before, _ = live.context_usage()
    event = live.compact()
    if event.type == "compaction":
        repo.replace_messages(conversation_id, live.persistable_messages())
        after, _ = live.context_usage()
        message = (
            f"Context compacted: about {before:,} → {after:,} tokens. "
            "Older messages were replaced with a summary."
        )
    else:
        message = event.message.strip("[]")
    emit({"type": "notice", "message": message})
    emit({"type": "turn_finished", "steps_used": 0})


def _ralph_prompt(content: str) -> str | None:
    """The prompt for `/ralph [instruction]`, or None for any other message."""
    command, *instruction = content.split(maxsplit=1)[:2] or [""]
    if command != RALPH_COMMAND:
        return None
    return instruction[0].strip() if instruction else RALPH_CONTINUATION_PROMPT


def _run_turn(live, conversation_id: str, content: str, emit) -> None:
    if content.strip() == COMPACT_COMMAND:
        _run_compact(live, conversation_id, emit)
        return
    ralph_prompt = _ralph_prompt(content)
    if ralph_prompt is None:
        repo.set_title_if_default(conversation_id, content)
        events = live.send(content)
    else:
        events = live.tracing_ralph(ralph_prompt)
    pending_calls: dict[str, dict] = {}
    saw_error = False
    for event in events:
        if event.type == "tool_call":
            pending_calls[event.call_id or ""] = {
                "name": event.name or "",
                "args": event.args or {},
            }
        elif event.type == "tool_result":
            call = pending_calls.get(event.call_id or "", {})
            repo.record_tool_run(
                conversation_id=conversation_id,
                call_id=event.call_id or "",
                name=event.name or call.get("name") or "",
                arguments=call.get("args"),
                result=event.result or "",
                duration_ms=event.duration_ms or 0,
            )
        elif event.type == "error":
            saw_error = True
        elif event.type == "turn_finished" and not saw_error:
            repo.replace_messages(conversation_id, live.persistable_messages())
        emit(event.to_dict())
