# Harness

A coding agent with a web chat UI and a terminal CLI. The agent runs a ReAct loop, calls tools, and keeps conversation history in SQLite. Both interfaces drive the same `AgentSession`.

| File | What it has |
| --- | --- |
| `backend/harness/agent.py` | The agent: `AgentSession` and its loop, `run_react_loop` |
| `backend/harness/cli.py` | The terminal chat |
| `backend/routes_chat.py`, `backend/turns.py`, `backend/runtime.py` | The web chat's backend: endpoints, running turns, live sessions |
| `frontend/src/` | The web chat's UI |

Default model: `openai/gpt-4o-mini` (OpenRouter). Default step budget: 25 tool rounds per user turn.

Diagrams of how it works: [docs/harness-flow.md](docs/harness-flow.md). Sessions, presence and timeouts: [docs/sessions-and-timeouts.md](docs/sessions-and-timeouts.md).

## Run

From the repo root, with the project virtualenv active and `.env` present (`OPENROUTER_API_KEY`, `TAVILY_API_KEY`):

```bash
# API
uvicorn backend.app:app

# UI
cd frontend && npm run dev
```

- Frontend: http://localhost:5173
- Backend: http://127.0.0.1:8000
- Default login: `Admin` / `Admin`

CLI (same agent, no browser):

```bash
python -m backend.harness.agent
```

CLI commands: `quit` or `exit` (ends the session and consolidates memory), `/compact`, `/ralph [instruction]`.

Create another user:

```bash
python -m backend.create_user <username>
```

## Chat UI

- Sign in, then start, rename, reopen, and delete conversations. Each user sees only their own chats. The sidebar lists newest first and shows each chat’s last-updated date.
- User bubbles are labeled `user`. Agent replies are labeled `agent`. While a turn is running, the agent bubble shows `Thinking`. When a tool is running, it shows `Running <name>`.
- **Stop** asks the current turn to halt between steps. A tool already in progress finishes first.
- Type `/` in the message box to see the commands. Pick one with the arrow keys and Enter, or click it. Tab fills in the name, and Escape closes the list. The commands are listed in `frontend/src/commands.ts`.
- `/ralph` keeps the agent working on the plan until the goal is met. Add an instruction after it to replace the default `continue`.
- `/clear` deletes all messages in the open chat, after you confirm, and closes its sandbox. The chat, workspace files, memory and skills stay. Use `/end` first to save what was learned to memory.
- `/end` does the same as **End session**.
- Type `/compact` to summarize older messages now. The result appears above the message box. The last 3 user turns stay as they are, so shorter chats are skipped.
- Tool calls appear as a list with name, main argument, duration, full arguments, and result. Click one to collapse it.
- The status bar shows context usage (`tokens / 60,000`) and steps used (`steps / step budget`).
- Pick the model from the menu under the chat title, or in Settings. It applies to all your chats from the next message. The choices come from `backend/harness/models.py`; edit that file and restart the backend to change them.
- Settings has the chat model, the image model and the step budget. The image model is used when you ask for an image. Its choices are `IMAGE_MODELS` in the same file.
- Images the agent makes appear in the chat and are saved in the `images` folder of the workspace. Ask for a change to edit one.
- **Browser** switches the agent's browser between headless and full mode, and shows the full one live. See [Browser](#browser).
- **Workspace** opens one side panel with five tabs: Plan, Memory, Files, Skills, and MCP.
- The **Files** tab lists the shared workspace. You can preview a text file or an image, download it, upload a text file, or delete a file. `AGENTS.md` and `plan.md` stay managed by the harness. A `write` tool row also has a Download button for the file it created.
- The **Plan** tab shows `plan.md`, and the **Memory** tab shows `AGENTS.md`.
- The **Skills** tab lists workspace skills and can add, edit or delete a skill.
- **End session** rewrites `backend/workspace/AGENTS.md` from the conversation.

## What the agent can do

All file tools stay inside `backend/workspace`. Paths that escape the workspace are refused.

| Tool | What it does |
| --- | --- |
| `read` | Read a workspace file |
| `write` | Create or overwrite a workspace file |
| `list` | List a workspace directory |
| `mkdir` | Create a directory, including parents |
| `delete` | Delete a file. Directories are refused |
| `git_status` | Short git status of the workspace |
| `git_diff` | Unstaged diff, optionally one path |
| `git_log` | Recent commits |
| `git_commit` | Stage everything and commit |
| `git_checkout` | Switch branch or commit |
| `git_branch` | List branches, or create one (does not switch to it) |
| `bash` | Run a shell command in the Docker sandbox |
| `browser_open` | Open a web page in Chromium and return its text |
| `browser_read` | Read the open page again, or only the lines containing some text |
| `browser_click` | Click a numbered link or button on the page |
| `browser_type` | Fill a numbered field or pick from a dropdown, optionally pressing Enter |
| `generate_image` | Create an image, or edit workspace images, with the image model from Settings |
| `web_search` | Search the web through Tavily |
| `auto_suggest` | Google autocomplete suggestions for a keyword |
| `questions` | Google question suggestions for a keyword, Hebrew or English only |
| `recall` | Semantic search over the `knowledge/` corpus |
| `remember` | Add, replace or remove a short durable note in `AGENTS.md` |
| `update_plan` | Update `plan.md` (`todo`, `done`, or `blocked`) |
| `list_skills` | List workspace skills and their `SKILL.md` paths |
| `add_skill` | Create `skills/<name>/SKILL.md` |
| `update_skill` | Replace an existing skill |
| `delete_skill` | Delete a skill and its folder, when you ask for it |
| `self_improve` | After praise, add what worked to a skill, correct one, or create one |
| `spawn_subagent` | Hand an independent subtask to a child agent |

`write` and `delete` will not touch `AGENTS.md` or `plan.md`. Memory goes through `remember`. Plans go through `update_plan`. They will not touch `skills/<name>/SKILL.md` either. Skills go through `add_skill`, `update_skill` and `delete_skill`.

`remember` categories: `project_identity`, `conventions`, `decisions`, `gotchas`, `active_tasks`.

## Running scripts

The agent can write a script into the workspace and run it:

1. `write` the file, for example `scrape.py`
2. `bash` with `python3 scrape.py`

`bash` runs inside Docker image `agent-harness:0.4`, with the workspace mounted at `/workspace`. The image includes Python 3.11, pip, git, curl, Node 20, and Playwright with Chromium. Each command starts in `/workspace` and times out after 60 seconds. `cd` does not persist to the next call.

The allow-list is the first word of each command segment:

`python`, `python3`, `pip`, `pip3`, `node`, `npm`, `ls`, `cat`, `wc`, `grep`, `find`, `head`, `tail`, `curl`, `which`, `echo`, `pwd`, `git`

Always refused: `rm`, `sudo`, `dd`, `mkfs`, `mv`.

The policy checker splits on `;`, `&&`, `||`, and `|` without understanding quotes. A one-liner such as `python3 -c "import requests; from bs4 ..."` is refused because `from` is treated as a separate command. Put the code in a file and run `python3 script.py`.

The agent can install packages with `pip install` and `npm install`. Both install inside the sandbox only and are lost when it stops (see [Sessions](#sessions)). `node_modules` is a volume private to the sandbox, so on the host that folder stays empty. `package.json` and `package-lock.json` are saved in the workspace.

Git tools run on the host workspace, not inside the sandbox.

## MCP servers

Add, remove, and turn MCP servers on or off in **Workspace > MCP**. Each user has their own list. Changes apply from the next message. The agent sees the tools as `mcp__<server>__<tool>`; subagents and the CLI do not get them.

- **Command** servers, such as `npx -y <package>` or `uvx <package>`, run in their own Docker container with the workspace at `/workspace`. Nothing is installed on the host.
- **URL** servers are reached over HTTP (or SSE when the path ends in `/sse`). The API key field is sent as `Authorization: Bearer ...`; other headers can be added too. Servers that need a browser sign-in (OAuth) are not supported.

Variables and headers are stored unencrypted in `data/harness.db`. The app shows only their names. Connections close by the same rules as sandboxes. The code is in `backend/harness/mcp_client.py`.

## Sessions

Each chat gets its own sandbox, which starts when the agent first runs a command or uses the browser. Chatting, files, git, skills, memory and images work without it, so they also work while Docker is off.

Sandboxes close, when the agent is not working, if:

- you have no page open for about 2 minutes (closed the tab, or logged out),
- the chat had no message for 5 minutes,
- you click **End session**, delete the chat, or the backend restarts.

The chat stays. The next command starts a new sandbox, without the old one's open page, cookies and installed packages.

If you close the page while the agent is working, it finishes and saves the reply first. The times are in `backend/harness/config.py`.

### How the backend knows a page is open

While you are signed in, the web page sends `POST /api/presence` when it loads, every 20 seconds, and whenever its tab is hidden or shown. These repeated lines in the backend log are normal.

The request has no body; the session cookie identifies the user. The backend keeps the time of each user's last check-in in memory. Every 15 seconds it looks for users who have not checked in for `UI_CLOSED_TIMEOUT_SEC` (120) and closes their sandboxes and MCP connections, unless the agent is working.

An open page does not keep you signed in: the idle timeout in [Auth and storage](#auth-and-storage) still applies.

The page side is in `frontend/src/App.tsx` (`PRESENCE_INTERVAL_MS`), the backend side in `backend/runtime.py`, and the timeouts in `backend/harness/config.py`.

## Browser

The `browser_*` tools use Chromium inside the sandbox. Pick how it starts with the **Browser** button above the chat:

- **Headless** (default): no window. Lighter, and it cannot be watched.
- **Full**: normal Chromium on a virtual screen. The panel shows it live, and you can click and type in it, for example to sign in to a site yourself.

The choice is saved per user and applies to the next page the agent opens after your next message. Switching restarts the browser but keeps its cookies. The agent works in the first tab. While the live view is open, the chat does not count as idle. The CLI always uses the default, `BROWSER_MODE` in `backend/harness/config.py`.

The live view is VNC, passed through the backend (`backend/routes_browser.py`), so only the signed-in owner of the chat can open it. The sandbox's VNC port is random, protected by a password, and open to this computer only.

The page stays open between calls and is lost when the sandbox stops. Only one tab is kept. The agent's own Python scripts can use Playwright too.

The code that drives Chromium is `backend/harness/sandbox/browser.py`. It is copied into the image, so rebuild after changing it, the Dockerfile, or on a new computer:

```bash
docker build -t agent-harness:0.4 backend/harness/sandbox
```

## Web search and recall

`web_search` asks Tavily for a short answer plus sources. To open a page or click through a site, the agent uses the browser tools.

`auto_suggest` calls Google's suggest endpoint and returns completion strings for a keyword. Optional `lang` sets the suggestion language (`he`, `en`, and so on). It does not return pages or prices.

`questions` expands a keyword with question prefixes and collects Google suggestions. Only `he` and `en` are supported. Hebrew queries are `keyword prefix`. English queries are `prefix keyword`. There is a 500 ms pause between prefix lookups. It does not return pages or prices.

`recall` searches a Chroma index built from `knowledge/` at the repo root. Build or rebuild it with:

```bash
python -m backend.harness.rag_index
```

There is no corpus until files are added under `knowledge/`.

## Memory, plans, and context

- `AGENTS.md` is loaded at the start of every session. Ending a session asks the model to update it.
- `AGENTS.md` is sent with every message, so its size is limited by `AGENTS_MD_MAX_CHARS` (4,000 characters) in `backend/harness/config.py`. When it is full, `remember` must replace or remove an old entry, and ending a session shortens the file. `AGENTS_MD_MAX_ENTRY_CHARS` (300) limits one entry.
- `plan.md` is loaded when it exists. On multi-step work the agent is told to keep it current.
- Skills live in `backend/workspace/skills/<name>/SKILL.md`. The session catalog lists each skill's name and description. The agent reads the full file when a task matches, and can add a skill with `add_skill`. Deleting a skill, in the **Skills** tab or with `delete_skill`, first commits it to the workspace's git repo, so it can be restored.
- When your message starts with praise, such as "great", "good" or "מעולה", the agent is reminded to save what worked with `self_improve`. It decides whether there is something reusable. It can add a lesson, replace one exact passage or create a skill, and each version is committed to the workspace's git repo. The words are in `backend/harness/tools/improve.py`.
- Context is compacted when prompt tokens reach 60,000. The last 3 user turns stay verbatim. The UI shows the current estimate against that limit.
- Very large tool outputs can be trimmed to a head and tail, with the full text written under `backend/workspace/.tool_outputs/`.

## Subagents and Ralph

`spawn_subagent` runs a child ReAct loop in the same workspace and sandbox, then returns only a summary. Children cannot spawn more children, update the plan, write memory, or add skills. Their step budget is 15.

`/ralph [instruction]` works in the CLI and the web chat. While `plan.md` has open work or the goal is not met, it restarts the agent with a fresh context, up to 10 times. It needs a plan and an earlier task in the chat. In the web chat it first checks whether the goal is already met, shows its progress above the message box, and **Stop** ends it. Older messages stay in the chat, but the agent no longer sees them. All chats share one `plan.md`.

## Tracing (Arize)

The agent can send traces to [Arize AX](https://app.arize.com). It is off until both keys are in `.env`:

```
ARIZE_SPACE_ID=...
ARIZE_API_KEY=...
```

In Arize, **Settings > API keys** shows the Space ID and creates the API key. Restart the backend afterwards; it prints `[Tracing to Arize is on]`. Optional variables:

| Variable | Use |
| --- | --- |
| `ARIZE_PROJECT_NAME` | Project in Arize. Default `custom-harness` |
| `ARIZE_COLLECTOR_ENDPOINT` | For an EU account: `https://otlp.eu-west-1a.arize.com/v1` |
| `OPENINFERENCE_HIDE_INPUTS`, `OPENINFERENCE_HIDE_OUTPUTS` | `true` leaves the text out and keeps timing, tokens and cost |

Each message is one trace with its model calls (tokens, cost), tool calls and subagents. Traces of one chat share a session. Memory updates, `/compact` and `/ralph` are traced too. The image model and the `recall` embeddings show only as tool calls, without their cost.

Unless hidden, traces contain everything the model sees for all users: messages, `AGENTS.md`, file contents and web pages the agent read, and MCP results. The code is in `backend/harness/tracing.py`.

## Auth and storage

- Username and password login. Session cookie is httpOnly. Idle timeout is 8 hours; absolute timeout is 7 days.
- Conversations, messages, tool runs, users, and settings live in `data/harness.db`.
- API keys stay in `.env` on the server. They are not sent to the browser.



activate .\.venv\Scripts\Activate.ps1:

## activate backend
   .\.venv\Scripts\python.exe -m uvicorn backend.app:app  

## run tests
.\.venv\Scripts\python.exe -m backend.tests.basic