"""The agent: AgentSession and its ReAct loop.

The web backend (runtime.py, turns.py) and the terminal (cli.py) both use this
class, so there is one loop to maintain. `send()` yields events as tools run.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

from openrouter import OpenRouter

from backend.harness.config import (
    AGENTS_MD_MAX_CHARS,
    BROWSER_MODE,
    COMPACTION_KEEP_RECENT,
    COMPACTION_THRESHOLD,
    IMAGE_MODEL,
    MODEL,
    PLAN_REMINDER_INTERVAL,
    RALPH_MAX_CONTINUATIONS,
    STEP_BUDGET,
)
from backend.harness.context import Compactor
from backend.harness.core.events import Event
from backend.harness.core.messages import serialize_message, serialize_messages
from backend.harness.memory import (
    list_workspace_files,
    load_agents_md,
    save_agents_md,
    validate_agents_md_structure,
)
from backend.harness.planing import (
    build_reminder_message,
    has_open_items,
    load_plan_for_injection,
)
from backend.harness.ralph import (
    build_cap_hit_notice,
    build_no_goal_refusal,
    build_no_plan_refusal,
    is_goal_met,
    should_fire,
)
from backend.harness.skills import SKILLS_CATALOG_HEADER, load_skills_catalog
from backend.harness.sandbox import Sandbox
from backend.harness.mcp_client import TOOL_PREFIX, UserMcpTools
from backend.harness import tracing
from backend.harness.tools import registry
from backend.harness.tools.bash import set_sandbox
from backend.harness.tools.image import set_image_model
from backend.harness.tools.improve import build_praise_reminder, is_praise


SYSTEM_PROMPT = (Path(__file__).parent / "prompts" / "system.txt").read_text(
    encoding="utf-8"
)

SESSION_END_MEMORY_PROMPT = (
    Path(__file__).parent / "prompts" / "session_end_memory.txt"
).read_text(encoding="utf-8")


# Saved where Ralph restarted the context. Messages up to the last marker stay
# in the chat, but the model no longer gets them.
RESTART_MARKER = {"role": "system", "content": "[Context restarted by /ralph]"}


def split_at_restart(history: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split saved history into (kept for the chat only, sent to the model)."""
    for index in range(len(history) - 1, -1, -1):
        if _is_restart(history[index]):
            return history[: index + 1], history[index + 1 :]
    return [], history


def _is_restart(message: dict) -> bool:
    """True for the marker Ralph leaves where it restarted the context."""
    return (
        message.get("role") == "system"
        and message.get("content") == RESTART_MARKER["content"]
    )


def _last_request(history: list[dict]) -> str | None:
    """The user's last own message, skipping the prompts Ralph added."""
    for index in range(len(history) - 1, -1, -1):
        by_ralph = index > 0 and _is_restart(history[index - 1])
        if history[index].get("role") == "user" and not by_ralph:
            return history[index].get("content")
    return None


def budget_hit_message(step_budget: int) -> str:
    """The instruction that asks the model to wrap up when its steps run out."""
    return (
        f"You've reached the step budget for this turn ({step_budget} tool calls). "
        "Do not make any more tool calls. Instead, respond directly to the user with:\n\n"
        "1. What you accomplished in this turn.\n"
        "2. What remains to be done.\n"
        "3. What the user should ask next to continue the work.\n\n"
        "Your response will be the final message for this turn. The user will "
        "reply to it and you can continue from there.\n"
    )


def build_initial_messages() -> list[dict]:
    """System prompt, AGENTS.md, plan.md (if present), and the skills catalog."""
    agents_md = load_agents_md()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "system", "content": agents_md},
    ]
    plan_content = load_plan_for_injection()
    if plan_content is not None:
        messages.append({
            "role": "system",
            "content": f"## Current plan (from workspace/plan.md)\n\n{plan_content}",
        })
    messages.append({
        "role": "system",
        "content": load_skills_catalog(),
    })
    return messages


def consolidate_memory(messages: list, client, model: str = MODEL) -> str:
    """Rewrite AGENTS.md from the session history. Returns a status string."""
    try:
        current_agents_md = load_agents_md()
        consolidation_context = (
            f"{SESSION_END_MEMORY_PROMPT}\n\n"
            f"Size limit: {AGENTS_MD_MAX_CHARS} characters for the whole file. Aim for "
            f"{AGENTS_MD_MAX_CHARS * 3 // 4}. It has {len(current_agents_md)} now.\n\n"
            f"=== Workspace files ===\n{list_workspace_files()}\n\n"
            f"=== Current AGENTS.md ===\n{current_agents_md}\n"
        )
        consolidation_messages = serialize_messages(messages) + [
            {"role": "system", "content": consolidation_context},
        ]
        proposed = ""
        for _attempt in range(3):
            response = tracing.chat(
                client, "update_memory", model=model, messages=consolidation_messages
            )
            reply = response.choices[0].message.content
            if not reply:
                continue  # Some models do this now and then; ask again.
            proposed = reply
            if len(proposed) <= AGENTS_MD_MAX_CHARS:
                break
            # Models cannot count characters well, so tell it the result.
            consolidation_messages += [
                {"role": "assistant", "content": proposed},
                {
                    "role": "user",
                    "content": (
                        f"This has {len(proposed)} characters, and the limit is "
                        f"{AGENTS_MD_MAX_CHARS}. Shorten it to about "
                        f"{AGENTS_MD_MAX_CHARS * 3 // 4}: merge entries and drop the "
                        "least useful ones. Output only the full file."
                    ),
                },
            ]
        if not proposed:
            return "Memory consolidation returned empty content. Keeping current AGENTS.md."
        if not validate_agents_md_structure(proposed):
            return (
                "Memory consolidation returned malformed structure "
                "(missing section headers). Keeping current AGENTS.md."
            )
        if len(proposed) > max(AGENTS_MD_MAX_CHARS, len(current_agents_md)):
            return (
                f"Memory consolidation returned {len(proposed):,} characters; the limit "
                f"is {AGENTS_MD_MAX_CHARS:,}. Keeping current AGENTS.md."
            )
        save_agents_md(proposed)
        return "Memory updated."
    except Exception as e:
        return f"Memory consolidation failed: {e}. Keeping current AGENTS.md."


class AgentSession:
    """One conversation's ReAct loop, sandbox, and message history."""

    def __init__(
        self,
        sandbox: Sandbox | None,
        client: OpenRouter,
        history: list[dict] | None = None,
        *,
        model: str | None = None,
        image_model: str | None = None,
        browser_mode: str | None = None,
        step_budget: int | None = None,
        conversation_id: str | None = None,
        mcp: UserMcpTools | None = None,
    ):
        """Set up the chat. `history` is its saved messages, if it has any."""
        self.sandbox = sandbox
        self.client = client
        self.model = model or MODEL
        self.image_model = image_model or IMAGE_MODEL
        self.browser_mode = browser_mode or BROWSER_MODE
        self.step_budget = step_budget if step_budget is not None else STEP_BUDGET
        self.conversation_id = conversation_id
        self.mcp = mcp
        self.compactor = Compactor(client)
        self.turns_since_reminder = 0
        self.last_substantive_input: str | None = _last_request(history or [])
        self._cancel = threading.Event()

        bootstrap = build_initial_messages()
        self._bootstrap_len = len(bootstrap)
        # Messages from before the last Ralph restart: saved, not sent to the model.
        self._archived, current = split_at_restart(serialize_messages(history or []))
        self._messages = bootstrap + current


    @property
    def messages(self) -> list[dict]:
        """Everything the model gets, including the system messages at the start."""
        return self._messages

    def persistable_messages(self) -> list[dict]:
        """History without the rebuilt system prompt / AGENTS.md / plan / skills."""
        return self._archived + serialize_messages(self._messages[self._bootstrap_len :])

    def _refresh_skills_catalog(self) -> None:
        """Update the skills list in the system messages, in case skills changed."""
        catalog = load_skills_catalog()
        for index, message in enumerate(self._messages[: self._bootstrap_len]):
            content = message.get("content") or ""
            if message.get("role") == "system" and content.startswith(SKILLS_CATALOG_HEADER):
                self._messages[index] = {"role": "system", "content": catalog}
                return
        self._messages.insert(self._bootstrap_len, {"role": "system", "content": catalog})
        self._bootstrap_len += 1

    def request_cancel(self) -> None:
        """Ask the current turn to stop between steps."""
        self._cancel.set()

    def clear_cancel(self) -> None:
        """Forget an earlier Stop, so a new turn can run."""
        self._cancel.clear()

    def cancelled(self) -> bool:
        """True if the user pressed Stop during this turn."""
        return self._cancel.is_set()

    def _close_open_tool_calls(self) -> None:
        """Fill missing tool results so a cancelled turn stays valid history."""
        answered: set[str] = set()
        for message in reversed(self._messages):
            role = message.get("role")
            if role == "tool":
                call_id = message.get("tool_call_id")
                if call_id:
                    answered.add(call_id)
                continue
            if role == "assistant" and message.get("tool_calls"):
                for call in message["tool_calls"]:
                    call_id = call.get("id")
                    if call_id and call_id not in answered:
                        self._messages.append({
                            "role": "tool",
                            "tool_call_id": call_id,
                            "content": "[cancelled]",
                        })
                return
            return

    def _stop_if_cancelled(self, turn_id: str | None, steps_used: int) -> Iterator[Event] | None:
        """Return the events that end the turn if Stop was pressed, else None."""
        if not self.cancelled():
            return None
        self._close_open_tool_calls()
        return iter(
            (
                Event(type="notice", message="Turn stopped.", turn_id=turn_id),
                Event(type="turn_finished", steps_used=steps_used, turn_id=turn_id),
            )
        )

    def context_usage(self) -> tuple[int, bool]:
        """Return (tokens, estimated). Prefer the last real prompt_tokens."""
        real = self.compactor.get_last_token_count()
        if real > 0:
            return real, False
        return self.compactor.approximate_char_count(self._messages), True

    def context_usage_event(self, turn_id: str | None = None) -> Event:
        """The context size as an event, for the status bar."""
        tokens, estimated = self.context_usage()
        return Event(
            type="context_usage",
            turn_id=turn_id,
            prompt_tokens=tokens,
            context_limit=COMPACTION_THRESHOLD,
            extra={"estimated": estimated},
        )

    def _use_own_sandbox(self) -> None:
        """Point the tools at this chat's sandbox. Its container starts on first use."""
        if self.sandbox is None:
            self.sandbox = Sandbox()
        self.sandbox.browser_mode = self.browser_mode
        set_sandbox(self.sandbox)

    def stop_sandbox(self) -> None:
        """Stop this chat's container, if it has one. The next command starts a new one."""
        sandbox, self.sandbox = self.sandbox, None
        if sandbox is not None:
            sandbox.stop()

    def compact(self) -> Event | None:
        """Run compaction if needed. Returns a compaction event, or None."""
        before = self.compactor.get_last_token_count()
        with tracing.task("compact", self.conversation_id):
            new_messages = self.compactor.compact(self._messages)
        if new_messages is None:
            return Event(
                type="notice",
                message=(
                    "[Compaction skipped: not enough older history to summarize "
                    f"(need more than {COMPACTION_KEEP_RECENT} user turns).]"
                ),
            )
        self._messages.clear()
        self._messages.extend(serialize_messages(new_messages))
        approximate_after = self.compactor.approximate_char_count(self._messages)
        return Event(
            type="compaction",
            message=(
                f"[Context compacted at {before:,} tokens → ~{approximate_after:,} tokens. "
                f"Full history: .harness/context_log.jsonl]"
            ),
        )

    def maybe_compact(self) -> Event | None:
        """Compact only if the last request reached the limit. Returns the event, or None."""
        if self.compactor.should_compact():
            event = self.compact()
            if event and event.type == "compaction":
                return event
        return None

    def send(self, user_text: str) -> Iterator[Event]:
        """Run one user turn. Yields events as they happen."""
        yield from tracing.turn("turn", user_text, self.conversation_id, self._send(user_text))

    def _send(self, user_text: str) -> Iterator[Event]:
        """Prepare the turn, then run the loop. `send()` wraps this with tracing."""
        turn_id = uuid.uuid4().hex
        # Kept so a failed turn can be undone.
        snapshot = serialize_messages(self._messages)
        snapshot_reminder = self.turns_since_reminder
        snapshot_goal = self.last_substantive_input

        self.clear_cancel()
        yield Event(type="turn_started", turn_id=turn_id)

        try:
            # Get skills, sandbox and MCP servers ready, and shorten a long context.
            self._refresh_skills_catalog()
            self._use_own_sandbox()
            problems = self.mcp.prepare() if self.mcp else ""
            if problems:
                yield Event(type="notice", message=problems, turn_id=turn_id)
            compaction = self.maybe_compact()
            if compaction is not None:
                yield compaction

            # Add the user's message, and a reminder if it praises earlier work.
            self.last_substantive_input = user_text
            has_worked = any(m.get("role") == "assistant" for m in self._messages)
            self._messages.append({"role": "user", "content": user_text})
            if has_worked and is_praise(user_text):
                self._messages.append({"role": "system", "content": build_praise_reminder()})

            # Every few turns, remind the model of open tasks in plan.md.
            self.turns_since_reminder += 1
            if (
                self.turns_since_reminder >= PLAN_REMINDER_INTERVAL
                and has_open_items()
            ):
                reminder = build_reminder_message()
                self._messages.append({"role": "system", "content": reminder})
                yield Event(
                    type="notice",
                    message=(
                        f"[Planning reminder injected — {self.turns_since_reminder} "
                        "turns since last]"
                    ),
                )
                self.turns_since_reminder = 0

            yield from self.run_react_loop(turn_id)
        except Exception as e:
            # The turn failed: go back to the messages from before it.
            self._messages = snapshot
            self.turns_since_reminder = snapshot_reminder
            self.last_substantive_input = snapshot_goal
            yield Event(type="error", message=str(e), turn_id=turn_id)
            yield Event(type="turn_finished", steps_used=0, turn_id=turn_id)

    def _tool_schemas(self) -> list[dict]:
        """The tools the model can call: the built-in ones and the user's MCP tools."""
        return registry.get_schemas() + (self.mcp.schemas if self.mcp else [])

    def _dispatch(self, name: str, arguments: dict) -> str:
        """Run one tool call and return its result as text."""
        if self.mcp is not None and name.startswith(TOOL_PREFIX):
            return self.mcp.call(name, arguments)
        return registry.dispatch(name, arguments, log=False)



    def run_react_loop(self, turn_id: str | None = None) -> Iterator[Event]:
        """Run the ReAct loop until a text reply or the step budget is hit."""
        turn_id = turn_id or uuid.uuid4().hex
        step_count = 0
        self._use_own_sandbox()
        set_image_model(self.image_model)

        # THE MAIN LOOP. Each pass asks the model once, then runs the tools it asked for.
        # It ends on a final answer, on Stop, or when the step budget is used up.
        while True:
            
            
            # 1. Stop here if the user pressed Stop.
            stopped = self._stop_if_cancelled(turn_id, step_count)
            if stopped is not None:
                yield from stopped
                return

            # 2. Ask the model what to do next, with all the messages and the tool list.
            response = tracing.chat(
                self.client,
                "chat",
                model=self.model,
                messages=serialize_messages(self._messages),
                tools=self._tool_schemas(),
            )
            # Note the context size, for the status bar and for compaction.
            if response.usage:
                self.compactor.record_token_usage(response.usage.prompt_tokens)
                yield self.context_usage_event(turn_id)

            message = response.choices[0].message

            # Stop may have been pressed while the model was answering.
            stopped = self._stop_if_cancelled(turn_id, step_count)
            if stopped is not None:
                yield from stopped
                return

            # 3. No tool calls means this is the final answer. The loop ends.
            if not message.tool_calls:
                content = message.content or ""
                if not content:
                    raise RuntimeError(
                        "Loop terminated but message.content is empty. "
                        "This shouldn't happen — check the API response and the "
                        "termination logic."
                    )
                self._messages.append({"role": "assistant", "content": content})
                yield Event(type="assistant_message", content=content, turn_id=turn_id)
                yield Event(type="turn_finished", steps_used=step_count, turn_id=turn_id)
                return

            # 4. Out of steps: ask for a summary, with tools turned off. The loop ends.
            if step_count >= self.step_budget:
                yield Event(type="budget_hit", steps=step_count, turn_id=turn_id)
                self._messages.append({
                    "role": "system",
                    "content": budget_hit_message(self.step_budget),
                })
                summary_response = tracing.chat(
                    self.client,
                    "budget_summary",
                    model=self.model,
                    messages=serialize_messages(self._messages),
                    tools=self._tool_schemas(),
                    tool_choice="none",
                )
                if summary_response.usage:
                    self.compactor.record_token_usage(
                        summary_response.usage.prompt_tokens
                    )
                    yield self.context_usage_event(turn_id)
                stopped = self._stop_if_cancelled(turn_id, step_count)
                if stopped is not None:
                    yield from stopped
                    return
                summary = summary_response.choices[0].message
                content = summary.content or ""
                if not content:
                    raise RuntimeError(
                        "Loop terminated but message.content is empty. "
                        "This shouldn't happen — check the API response and the "
                        "termination logic."
                    )
                self._messages.append({"role": "assistant", "content": content})
                yield Event(type="assistant_message", content=content, turn_id=turn_id)
                yield Event(type="turn_finished", steps_used=step_count, turn_id=turn_id)
                return

            # 5. Save the model's tool calls, then run them one by one.
            serialized = serialize_message(message)
            self._messages.append(serialized)
            for call in message.tool_calls:
                # Stop is checked before each tool. A running tool is not interrupted.
                stopped = self._stop_if_cancelled(turn_id, step_count)
                if stopped is not None:
                    yield from stopped
                    return
                arguments = json.loads(call.function.arguments)
                yield Event(
                    type="tool_call",
                    step=step_count + 1,
                    call_id=call.id,
                    name=call.function.name,
                    args=arguments,
                    turn_id=turn_id,
                )
                # Run the tool. If it fails, the result is the error text.
                started = time.perf_counter()
                result = tracing.tool(
                    call.function.name,
                    arguments,
                    lambda: self._dispatch(call.function.name, arguments),
                )
                duration_ms = int((time.perf_counter() - started) * 1000)
                # Add the result, so the model sees it on the next pass.
                self._messages.append({
                    "role": "tool",
                    "tool_call_id": call.id,
                    "content": result,
                })
                yield Event(
                    type="tool_result",
                    call_id=call.id,
                    result=result,
                    duration_ms=duration_ms,
                    name=call.function.name,
                    turn_id=turn_id,
                )
            # 6. One step is one round of tool calls, however many tools ran. Go back to 1.
            step_count += 1

    def rebuild_context(self) -> None:
        """Ralph attention reset: reload system prompt, AGENTS.md, and plan."""
        self._archived = self.persistable_messages() + [dict(RESTART_MARKER)]
        self.compactor.record_token_usage(0)  # the last count was for the old context
        bootstrap = build_initial_messages()
        self._bootstrap_len = len(bootstrap)
        self._messages = bootstrap

    def tracing_ralph(self, prompt: str) -> Iterator[Event]:
        """Restart the agent with a fresh context until the goal is met."""
        yield from tracing.turn("ralph", prompt, self.conversation_id, self._ralph(prompt))

    def _ralph(self, prompt: str) -> Iterator[Event]:
        """Check the goal, restart and run the loop, and repeat. `tracing_ralph()` adds tracing."""
        turn_id = uuid.uuid4().hex
        steps = 0
        self.clear_cancel()
        yield Event(type="turn_started", turn_id=turn_id)
        try:
            # Ralph needs a plan and an earlier task to know what the goal is.
            if load_plan_for_injection() is None:
                notice = build_no_plan_refusal()
            elif not should_fire(self.last_substantive_input):
                notice = build_no_goal_refusal()
            else:
                problems = self.mcp.prepare() if self.mcp else ""
                if problems:
                    yield Event(type="notice", message=problems, turn_id=turn_id)
                count = 0
                while True:
                    done, reason = is_goal_met(
                        self.client, self.last_substantive_input or "", self._messages
                    )
                    if self.cancelled():
                        notice = "[Ralph] Stopped."
                        break
                    if done:
                        notice = f"[Ralph] Goal met: {reason}"
                        break
                    if count == RALPH_MAX_CONTINUATIONS:
                        notice = build_cap_hit_notice(RALPH_MAX_CONTINUATIONS)
                        break
                    count += 1
                    self.rebuild_context()
                    self._messages.append({"role": "user", "content": prompt})
                    yield Event(
                        type="ralph_continuation",
                        content=prompt,
                        message=(
                            f"[Ralph] Continuation {count} of at most "
                            f"{RALPH_MAX_CONTINUATIONS}. Not done yet: {reason}"
                        ),
                        turn_id=turn_id,
                    )
                    for event in self.run_react_loop(turn_id):
                        if event.type == "turn_finished":
                            steps = event.steps_used or 0
                        yield event
                    if self.cancelled():
                        return
            yield Event(type="notice", message=notice, turn_id=turn_id)
            yield Event(type="turn_finished", steps_used=steps, turn_id=turn_id)
        except Exception as e:
            # Keep the finished work. turn_finished comes first, so it is saved.
            self._close_open_tool_calls()
            yield Event(type="turn_finished", steps_used=steps, turn_id=turn_id)
            yield Event(type="error", message=str(e), turn_id=turn_id)

    def end(self) -> str:
        """Run memory consolidation. Does not stop the sandbox."""
        with tracing.task("end_session", self.conversation_id):
            return consolidate_memory(self._messages, self.client, self.model)


if __name__ == "__main__":
    # `python -m backend.harness.agent` starts the terminal chat.
    from backend.harness.cli import run

    run()
