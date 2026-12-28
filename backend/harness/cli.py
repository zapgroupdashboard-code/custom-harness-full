"""Terminal chat. Uses the same AgentSession as the web chat; see agent.py."""

from __future__ import annotations

import os

from dotenv import load_dotenv
from openrouter import OpenRouter

from backend.harness import tracing
from backend.harness.agent import AgentSession
from backend.harness.config import (
    COMPACTION_THRESHOLD,
    MODEL,
    RALPH_CONTINUATION_PROMPT,
    RALPH_MAX_CONTINUATIONS,
)
from backend.harness.core.events import Event
from backend.harness.db import repo
from backend.harness.db.engine import init_db
from backend.harness.planing import load_plan_for_injection
from backend.harness.ralph import (
    build_cap_hit_notice,
    build_continuation_notice,
    build_no_goal_refusal,
    build_no_plan_refusal,
    is_goal_met,
    should_fire as ralph_should_fire,
)
from backend.harness.sandbox import Sandbox
from backend.harness.tools.registry import _format_tool_call


load_dotenv()

client = OpenRouter(api_key=os.environ.get("OPENROUTER_API_KEY", ""))


def _print_event(event: Event) -> None:
    """Show one agent event in the terminal."""
    if event.type == "tool_call":
        print(_format_tool_call(event.name or "", event.args or {}))
    elif event.type == "assistant_message":
        print(f"\nagent > {event.content}\n")
    elif event.type in {"notice", "compaction", "error"} and event.message:
        print(event.message)
    elif event.type == "budget_hit":
        print(f"[Step budget hit after {event.steps} tool rounds]")


def _persist_turn(conversation_id: str, session: AgentSession) -> None:
    """Save the chat's messages to the database."""
    repo.replace_messages(conversation_id, session.persistable_messages())


def _run_ralph(session: AgentSession, conversation_id: str, goal: str, continuation_prompt: str) -> None:
    """Run the agent, check the goal, and restart with a fresh context until it is met."""
    continuation_count = 0
    while True:
        for event in session.run_react_loop():
            _print_event(event)
        _persist_turn(conversation_id, session)

        is_done, reason = is_goal_met(session.client, goal, session.messages)
        if is_done:
            print(f"[Ralph] Goal met: {reason}")
            return

        continuation_count += 1
        if continuation_count > RALPH_MAX_CONTINUATIONS:
            print(build_cap_hit_notice(RALPH_MAX_CONTINUATIONS))
            return

        print(build_continuation_notice(continuation_count, reason))
        session.rebuild_context()
        session.messages.append({"role": "user", "content": continuation_prompt})


def run() -> None:
    """Run the agent's conversation loop until the user quits."""
    tracing.setup()
    init_db()
    try:
        Sandbox.cleanup_orphans()
    except Exception:
        # Docker is off. Only commands and the browser need it, and they say so.
        pass

    user = repo.get_or_create_cli_user()
    conversation = repo.create_conversation(user_id=user.id, model=MODEL)
    session = AgentSession(
        sandbox=None,
        client=client,
        conversation_id=conversation.id,
    )

    try:
        plan_content = load_plan_for_injection()
        if plan_content is not None:
            print(f"[Loaded plan.md into context: {len(plan_content):,} chars]")

        print(
            "Agent ready. Type 'quit' or 'exit' to leave. "
            "Type /compact to force compaction. "
            "Type /ralph [instruction] to hand execution to the Ralph loop.\n"
        )

        while True:
            # Shorten a long context before asking for input.
            compaction = session.maybe_compact()
            if compaction is not None:
                _print_event(compaction)
                _persist_turn(conversation.id, session)

            current_tokens = session.compactor.get_last_token_count()
            if current_tokens > 0:
                print(f"[Context: {current_tokens:,} / {COMPACTION_THRESHOLD:,} tokens]")

            try:
                user_input = input("you > ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\nInput closed. Exiting without memory consolidation.")
                break

            if user_input in {"quit", "exit"}:
                print("Consolidating memory...")
                print(session.end())
                repo.mark_ended(conversation.id, user.id)
                print("Goodbye.")
                break

            if not user_input:
                continue

            if user_input == "/compact":
                event = session.compact()
                if event is not None:
                    _print_event(event)
                    _persist_turn(conversation.id, session)
                continue

            if user_input == "/ralph" or user_input.startswith("/ralph "):
                if load_plan_for_injection() is None:
                    print(build_no_plan_refusal())
                    continue
                if not ralph_should_fire(session.last_substantive_input):
                    print(build_no_goal_refusal())
                    continue
                if user_input == "/ralph":
                    continuation_prompt = RALPH_CONTINUATION_PROMPT
                else:
                    continuation_prompt = user_input[len("/ralph "):].strip()
                    if not continuation_prompt:
                        continuation_prompt = RALPH_CONTINUATION_PROMPT
                with tracing.task("ralph", conversation.id):
                    _run_ralph(
                        session,
                        conversation.id,
                        goal=session.last_substantive_input or "",
                        continuation_prompt=continuation_prompt,
                    )
                continue

            # A normal message: run one turn, printing events and saving tool runs.
            repo.set_title_if_default(conversation.id, user_input)
            failed = False
            for event in session.send(user_input):
                _print_event(event)
                if event.type == "tool_result":
                    repo.record_tool_run(
                        conversation_id=conversation.id,
                        call_id=event.call_id or "",
                        name=event.name or "",
                        arguments=None,
                        result=event.result or "",
                        duration_ms=event.duration_ms or 0,
                    )
                if event.type == "error":
                    failed = True
            if not failed:
                _persist_turn(conversation.id, session)

    finally:
        session.stop_sandbox()
        tracing.flush()


if __name__ == "__main__":
    run()
