# How the harness works

Each diagram covers one part of the flow. The numbers are the defaults in [`config.py`](../backend/harness/config.py).

1. [The parts](#1-the-parts)
2. [One message, from start to finish](#2-one-message-from-start-to-finish)
3. [The agent loop](#3-the-agent-loop)
4. [Where each tool runs](#4-where-each-tool-runs)
5. [What the model sees](#5-what-the-model-sees)
6. [Commands](#6-commands)
7. [Memory and skills](#7-memory-and-skills)
8. [When the container starts and stops](#8-when-the-container-starts-and-stops)

## 1. The parts

```mermaid
flowchart LR
    subgraph pc["Your computer"]
        web["Web chat<br/>React, port 5173"]
        cli["CLI"]
        api["Backend<br/>FastAPI, port 8000"]
        session["AgentSession<br/>one per chat"]
        db[("SQLite<br/>data/harness.db")]
        ws[("Workspace<br/>backend/workspace")]
        subgraph docker["Docker"]
            box["Sandbox<br/>one per chat"]
            mcpbox["MCP command servers<br/>one container each"]
        end
    end

    models["OpenRouter<br/>chat and image models"]
    mcpurl["MCP URL servers"]

    web -->|"/api"| api
    api --> session
    cli --> session
    api <--> db
    cli <--> db
    session <--> models
    session <--> ws
    session --> box
    session --> mcpbox
    session --> mcpurl
    box <-->|"/workspace"| ws
    mcpbox <-->|"/workspace"| ws
```

- Each user sees only their own chats and MCP servers. The workspace, `AGENTS.md`, `plan.md` and skills are shared by everyone.
- The CLI uses the same `AgentSession`, without the web backend. It does not load MCP servers.

## 2. One message, from start to finish

```mermaid
sequenceDiagram
    actor User
    participant Web as Web chat
    participant API as Backend
    participant Agent as AgentSession
    participant Model as OpenRouter
    participant DB as SQLite

    User->>Web: Send a message
    Web->>API: POST /conversations/{id}/messages
    API->>API: Check sign-in, and that no turn is running
    API->>DB: Load the history, if the chat is not live
    API->>Agent: Start the turn in the background
    Agent->>Agent: Reload the skills list, connect MCP servers
    opt Context over the limit
        Agent->>Model: Summarize the older messages
    end
    Agent->>Agent: Add the message, and any reminders
    loop Until the model answers in text
        Agent->>Model: Messages and tool list
        Model-->>Agent: Tool calls, or the answer
        Agent->>Agent: Run the tools
        Agent-->>Web: Live events (SSE)
    end
    API->>DB: Save the messages
    API-->>Web: Turn finished
```

- **Reminders** are system messages. One is added when the message praises the agent's work, the other every 2 turns while `plan.md` has open tasks.
- The turn runs in the background, so it finishes and is saved even if you close the page.
- If a turn fails, the messages go back to how they were before it. Files that tools already changed stay changed.

Code: [`turns.py`](../backend/turns.py), [`runtime.py`](../backend/runtime.py), `send` in [`session.py`](../backend/harness/core/session.py)

## 3. The agent loop

```mermaid
flowchart TD
    start(["Message added"]) --> stop1{"Stop pressed?"}
    stop1 -->|Yes| stopped(["Turn stopped"])
    stop1 -->|No| ask["Ask the model"]
    ask --> calls{"Did it call tools?"}
    calls -->|No| answer(["Show the answer"])
    calls -->|Yes| budget{"Step budget used up?<br/>default 25"}
    budget -->|Yes| summary["Ask for a summary,<br/>with tools turned off"]
    summary --> answer
    budget -->|No| run["Run the tool calls one by one"]
    run --> add["Add the results to the messages"]
    add --> stop1
```

- One step is one round of tool calls, even if the model calls several tools in it.
- **Stop** is also checked after each model reply and before each tool. A tool that is already running finishes first.
- A failed tool does not end the turn. The model gets the error as the result and can try something else.

Code: `run_react_loop` in [`session.py`](../backend/harness/core/session.py)

## 4. Where each tool runs

```mermaid
flowchart LR
    call["Tool call"] --> kind{"Which tool?"}

    kind -->|"bash"| policy{"Command allowed?"}
    policy -->|No| refused["Refused"]
    policy -->|Yes| box["Docker sandbox"]
    kind -->|"browser_*"| box

    kind -->|"read, write, list, mkdir, delete, git_*"| files["Workspace, on your computer"]
    kind -->|"remember, update_plan, skill tools, self_improve"| managed["AGENTS.md, plan.md, skills/"]
    kind -->|"web_search, auto_suggest, questions"| internet["Search services"]
    kind -->|"generate_image"| image["Image model, saved in images/"]
    kind -->|"recall"| rag["Search in knowledge/"]
    kind -->|"mcp tools"| mcp["MCP server"]
    kind -->|"spawn_subagent"| sub["Subagent"]
    sub -->|"only its summary"| result

    refused --> result["Result goes back to the model"]
    box --> result
    files --> result
    managed --> result
    internet --> result
    image --> result
    rag --> result
    mcp --> result
```

- `write` and `delete` refuse `plan.md` and any `SKILL.md`, and `write` refuses `AGENTS.md`. Those files have their own tools.
- A **subagent** runs the same kind of loop with up to 15 steps and an empty history. It shares the workspace and sandbox. It cannot start other subagents or change the plan, memory or skills.

Code: [`tools/`](../backend/harness/tools), [`subagents.py`](../backend/harness/subagents.py), [`mcp_client.py`](../backend/harness/mcp_client.py)

## 5. What the model sees

```mermaid
flowchart TD
    subgraph fixed["Added to every chat, not saved with it"]
        direction TB
        a["System prompt"] --> b["AGENTS.md<br/>up to 4,000 characters"]
        b --> c["plan.md, if there is one"]
        c --> d["Skills: names and descriptions only"]
    end
    subgraph saved["Saved with the chat"]
        direction TB
        e["Summary of older messages,<br/>after compaction"] --> f["Messages, tool calls and results"]
    end
    fixed --> saved --> model["Sent to the model, with the tool list"]
```

All of this is sent again at every step, so a shorter context saves tokens.

**Compaction** keeps the last 3 user turns as they are and replaces everything older with a summary. It runs by itself at the start of a turn, when the last request used 60,000 tokens or more, or when you type `/compact`. A chat with 3 user turns or fewer is not compacted.

Code: `build_initial_messages` in [`session.py`](../backend/harness/core/session.py), [`compactor.py`](../backend/harness/context/compactor.py)

## 6. Commands

```mermaid
flowchart LR
    slash["Type /"] --> compact["/compact"]
    slash --> ralph["/ralph"]
    slash --> clear["/clear"]
    slash --> endc["/end"]

    compact --> compact2["Summarize older messages"]
    ralph --> ralph2["Keep working until the goal is met"]
    clear --> clear2["Delete this chat's messages"]
    clear2 --> close["Close the sandbox"]
    endc --> end2["Update AGENTS.md from the chat"]
    end2 --> close
```

`/clear` is only in the web chat. In the CLI, `quit` or `exit` does the same as `/end`.

### The Ralph loop

```mermaid
flowchart TD
    start(["/ralph"]) --> ready{"Is there a plan.md<br/>and an earlier task?"}
    ready -->|No| refuse(["Explain what is missing"])
    ready -->|Yes| open{"Open tasks in plan.md?"}
    open -->|No| judge{"Does a model agree<br/>that the goal is met?"}
    judge -->|Yes| done(["Goal met"])
    open -->|Yes| cap{"Already restarted<br/>10 times?"}
    judge -->|No| cap
    cap -->|Yes| limit(["Stop and report"])
    cap -->|No| fresh["Start with a fresh context"]
    fresh --> loop["Run the agent loop"]
    loop --> open
```

This is the web chat's order. The CLI runs the agent once before the first check.

Code: [`commands.ts`](../frontend/src/commands.ts), [`turns.py`](../backend/turns.py), [`ralph.py`](../backend/harness/ralph.py)

## 7. Memory and skills

```mermaid
flowchart TD
    learn["The agent learns a lasting fact"] --> remember["remember"]
    ended["You end the session"] --> review["A model reviews the chat<br/>and shortens the file"]
    remember --> agents[("AGENTS.md")]
    review --> agents

    praise["You praise the work"] --> useful{"Is the method reusable?"}
    useful -->|No| nothing["Save nothing"]
    useful -->|Yes| improve["self_improve"]
    save["You ask to save a workflow"] --> addskill["add_skill"]
    improve --> skills[("skills/name/SKILL.md")]
    addskill --> skills

    agents --> next["Later chats"]
    skills --> next
```

- `AGENTS.md` is sent in full. When it is full, `remember` has to replace or remove an old entry first.
- For skills, only the names and descriptions are sent. The agent reads the full `SKILL.md` when a task matches.
- `self_improve` and `delete_skill` commit to the workspace's git history, so their changes can be undone.

Code: [`agents_md.py`](../backend/harness/memory/agents_md.py), [`skills.py`](../backend/harness/skills.py), [`improve.py`](../backend/harness/tools/improve.py)

## 8. When the container starts and stops

```mermaid
stateDiagram-v2
    state "No container" as none
    state "Container running" as running

    [*] --> none
    none --> none: Chat, files, git, images
    none --> running: First command or browser action
    running --> running: More commands
    running --> none: No message for 5 minutes
    running --> none: Page closed for 2 minutes
    running --> none: End, clear or delete the chat
    running --> none: Backend restarts
```

- A container is not closed for being unused while the agent is working.
- Files in the workspace stay. Installed packages and the open browser page are lost with the container.
- If Docker is off, chats still work. Only commands, the browser and MCP command servers need it.
- Starting the backend or the CLI removes every harness container, including ones the other is using.

Code: [`docker_sandbox.py`](../backend/harness/sandbox/docker_sandbox.py), `close_unused_sessions` in [`runtime.py`](../backend/runtime.py)
