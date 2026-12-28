# Plan: Web UI for the harness (Vite + React + FastAPI + SQLite)

> This is the original plan, so its file names and layout are out of date. `AgentSession`
> is now in `backend/harness/agent.py` (not `core/session.py`), and the CLI is in
> `backend/harness/cli.py`. For how it works today, see [harness-flow.md](harness-flow.md).

## Goal

Replace the terminal loop in `harness/agent.py` with a browser UI, while
keeping the CLI working. The user should be able to:

- start, rename, reopen and delete conversations (stored in SQLite)
- chat with the agent and see each tool call and its result live, as it happens
- end a session (which runs memory consolidation into `AGENTS.md`)
- see and change basic settings (model, step budget)

Scope for v1: a small number of users, each logging in with a username and
password (see Phase 3b). Each user sees only their own conversations.

---

## Architecture

```
┌──────────────────────┐   HTTP + SSE    ┌───────────────────────────┐
│  ui/  (Vite + React) │ ──────────────▶ │  harness/server (FastAPI) │
│  localhost:5173      │ ◀────────────── │  localhost:8000           │
└──────────────────────┘   events        └─────────────┬─────────────┘
                                                       │
                     ┌─────────────────────┬───────────┼──────────────┐
                     ▼                     ▼           ▼              ▼
              AgentSession          SQLite (data/   Docker         OpenRouter
              (the ReAct loop,      harness.db)     sandbox        / Tavily
              extracted from
              agent.py)
```

Key decision: **the agent loop moves out of `run()` into a reusable class**.
The CLI and the FastAPI server both drive the same class, so there is one
loop to maintain.

---

## Target folder layout

```
custom-harness/
├── harness/
│   ├── core/
│   │   ├── session.py        # AgentSession: the ReAct loop, emits events
│   │   └── events.py         # event dataclasses (ToolCall, ToolResult, ...)
│   ├── db/
│   │   ├── engine.py         # SQLAlchemy engine + session factory
│   │   ├── models.py         # tables
│   │   └── repo.py           # save/load conversations and messages
│   ├── server/
│   │   ├── app.py            # FastAPI app, CORS, startup/shutdown hooks
│   │   ├── routes_chat.py    # conversations + streaming endpoint
│   │   ├── routes_auth.py    # login / logout / me / change password
│   │   ├── auth.py           # hashing, sessions, get_current_user, CSRF check
│   │   └── schemas.py        # Pydantic request/response models
│   ├── create_user.py        # CLI: python -m harness.create_user
│   ├── agent.py              # CLI, now a thin wrapper around AgentSession
│   └── ... (tools, rag, memory, sandbox unchanged)
├── ui/                       # Vite + React + TypeScript app
├── data/harness.db           # SQLite file (gitignored)
└── docs/ui-plan.md           # this file
```

---

## Phase 0: fix what the refactor depends on

These are problems in the current code that will cause trouble once the loop
runs inside a web server:

1. **Memory consolidation calls the wrong API.** `agent.py:66` calls
   `client.chat.completions.create(...)`, but `client` is the `OpenRouter`
   SDK client. The rest of the file uses `open_router.chat.send(...)`. So
   consolidation probably always fails, and the `except` block hides the
   error. Change it to `client.chat.send(model=MODEL, messages=...)`.
2. **The sandbox is a module-level global.** `harness/tools/bash.py` keeps a
   single `_sandbox` set with `set_sandbox()`. That's fine for one CLI
   process; for the server, see Phase 1, step 3.
3. **`Sandbox.start()` deletes every `agent-harness-*` container.** In the
   server, starting a second sandbox would kill the first. Move the orphan
   cleanup into a separate call that runs once, at server startup.
4. **`AGENTS.md` is loaded at import time** (`agents_md = load_agents_md()`
   at module level). Load it when each session starts instead, so a new
   conversation sees memory written by the previous one.
5. Minor: `bash.py` defines `_combine_output` twice, and the indexer calls
   `read_text()` without `encoding="utf-8"`, which can break on Windows.

---

## Phase 1: extract `AgentSession`

`harness/core/session.py`:

```python
class AgentSession:
    def __init__(self, sandbox, client, history: list[dict] | None = None): ...

    def send(self, user_text: str) -> Iterator[Event]:
        """Run one user turn. Yields events as they happen."""

    def end(self) -> None:
        """Run memory consolidation (the old _consolidate_memory)."""

    @property
    def messages(self) -> list[dict]: ...
```

Events, all JSON-serialisable (`harness/core/events.py`):

| Event              | Fields                               | When                                   |
|--------------------|--------------------------------------|----------------------------------------|
| `turn_started`     | `turn_id`                            | user message accepted                  |
| `tool_call`        | `step`, `call_id`, `name`, `args`    | before running a tool                  |
| `tool_result`      | `call_id`, `result`, `duration_ms`   | after the tool returns                 |
| `budget_hit`       | `steps`                              | `STEP_BUDGET` reached                  |
| `assistant_message`| `content`                            | final text reply                       |
| `error`            | `message`                            | the turn failed (and was rolled back)  |
| `turn_finished`    | `steps_used`                         | always last                            |

Steps:

1. Move the body of the `while True` loop from `agent.py` into `send()`,
   replacing every `print` with a `yield` of the matching event.
2. Rewrite `agent.py` as a CLI that loops over `session.send()` and prints
   each event. Check that the CLI behaves exactly as before.
3. Sandbox: change `bash.py` so the tool gets its sandbox from the current
   session instead of a global. The simplest option is a
   `contextvars.ContextVar[Sandbox]` that `AgentSession.send()` sets before
   dispatching tools. For v1 you can run **one sandbox per conversation**,
   created when it is first used and stopped on "end session" or after an
   idle timeout.

---

## Phase 2: SQLite database

Use **SQLAlchemy 2.0** (`pip install sqlalchemy`). Put the database file at
`data/harness.db` and add `data/` to `.gitignore`. Add
`DB_PATH: str = "data/harness.db"` to `config.py`.

### Tables

**conversations**

| column        | type      | notes                                         |
|---------------|-----------|-----------------------------------------------|
| id            | TEXT PK   | uuid4                                         |
| user_id       | INTEGER FK| → users.id, owner; every query filters on it  |
| title         | TEXT      | first user message, truncated; user can rename|
| model         | TEXT      | model used (defaults to `config.MODEL`)       |
| status        | TEXT      | `active` / `ended`                            |
| created_at    | DATETIME  |                                               |
| updated_at    | DATETIME  | for sorting the sidebar                       |

**messages**: the exact history sent to the model, so a conversation can be
reloaded and continued.

| column          | type     | notes                                           |
|-----------------|----------|-------------------------------------------------|
| id              | INTEGER PK |                                               |
| conversation_id | TEXT FK  | → conversations.id, `ON DELETE CASCADE`         |
| seq             | INTEGER  | order within the conversation                   |
| role            | TEXT     | `system` / `user` / `assistant` / `tool`        |
| content         | TEXT     |                                                 |
| tool_calls      | JSON     | for assistant messages that call tools          |
| tool_call_id    | TEXT     | for `tool` messages                             |
| created_at      | DATETIME |                                                 |

**tool_runs**: one row per tool execution, for the UI and for debugging.

| column          | type     | notes                          |
|-----------------|----------|--------------------------------|
| id              | INTEGER PK |                              |
| conversation_id | TEXT FK  |                                |
| call_id         | TEXT     | matches `messages.tool_call_id`|
| name            | TEXT     | e.g. `bash`, `web_search`      |
| arguments       | JSON     |                                |
| result          | TEXT     |                                |
| duration_ms     | INTEGER  |                                |
| created_at      | DATETIME |                                |

The `users` and `sessions` tables are defined in Phase 3b.

Don't store the system prompt and `AGENTS.md` messages per conversation.
Rebuild them when a session loads, so prompt edits take effect.

### Repository functions (`harness/db/repo.py`)

- `create_conversation(model) -> Conversation`
- `list_conversations() -> list[Conversation]`
- `load_messages(conversation_id) -> list[dict]` (returned in the model's message format)
- `append_messages(conversation_id, messages: list[dict])` (at the end of each turn)
- `record_tool_run(...)`
- `rename_conversation`, `delete_conversation`, `mark_ended`

Write messages **once per finished turn**, not per event. A failed turn is
rolled back in memory (as today) and never reaches the database.

Turn on `PRAGMA foreign_keys=ON` and `PRAGMA journal_mode=WAL` when the
engine connects.

---

## Phase 3: FastAPI backend

Install: `pip install fastapi "uvicorn[standard]" sqlalchemy`, and add them
to `requirements.txt`.

### Endpoints

Every endpoint below except `/api/health` requires a logged-in user
(`Depends(get_current_user)`, see Phase 3b). Conversation endpoints return
`404` (not `403`) when the conversation belongs to another user, so they
don't reveal that it exists.

| Method | Path                                   | Purpose                                     |
|--------|----------------------------------------|---------------------------------------------|
| GET    | `/api/health`                          | Docker reachable, API keys present          |
| GET    | `/api/conversations`                   | sidebar list                                |
| POST   | `/api/conversations`                   | create; returns `id`                        |
| GET    | `/api/conversations/{id}`              | metadata + messages + tool runs             |
| PATCH  | `/api/conversations/{id}`              | rename                                      |
| DELETE | `/api/conversations/{id}`              | delete (stops its sandbox)                  |
| POST   | `/api/conversations/{id}/messages`     | send a user message; **streams events (SSE)** |
| POST   | `/api/conversations/{id}/end`          | memory consolidation + stop sandbox         |
| GET    | `/api/settings` / PUT `/api/settings`  | model, step budget                          |

### Streaming

- `AgentSession.send()` is **blocking**: the OpenRouter SDK call and Docker
  `exec_run` are both synchronous. Don't run it directly in an `async`
  route. Run it in a worker thread (`asyncio.to_thread` or
  `starlette.concurrency.iterate_in_threadpool`) and pass the events back
  through an `asyncio.Queue`.
- Return a `StreamingResponse(media_type="text/event-stream")` where each
  event is written as `data: {json}\n\n`.
- Allow one turn at a time per conversation (keep an `asyncio.Lock` per
  conversation id). Return `409` if a turn is already running.
- Keep live `AgentSession` objects in an in-memory dict keyed by conversation
  id. When one is missing (after a server restart), rebuild it from
  `load_messages()`.

### App lifecycle (`app.py`)

- **startup:** create the DB tables, call `load_dotenv()`, run the sandbox
  orphan cleanup once.
- **shutdown:** stop every live sandbox.
- CORS: allow `http://localhost:5173` in development. With the Vite proxy
  (below) you may not need CORS at all.

Run with: `uvicorn harness.server.app:app --reload --host 127.0.0.1 --port 8000`

---

## Phase 3b: authentication (username + password, server-side sessions)

### Approach

- Users log in with a **username and password**. Passwords are hashed with
  **bcrypt** (already in `requirements.txt`). Call the `bcrypt` package
  directly; `passlib` is unmaintained.
- After login the server creates a **session row in SQLite** and sends the
  browser a random session ID in an **`httpOnly` cookie**.
- **Why not JWT:** a server-side session can be revoked instantly (logout,
  password change, "log out everywhere"). A JWT stays valid until it expires.
- There is **no public sign-up**. Users are created from the command line:
  `python -m harness.create_user <username>` (prompts for the password twice).

### Tables

**users**

| column        | type        | notes                                          |
|---------------|-------------|------------------------------------------------|
| id            | INTEGER PK  |                                                |
| username      | TEXT UNIQUE | stored lowercase, `COLLATE NOCASE`             |
| password_hash | TEXT        | bcrypt hash (includes salt and cost)           |
| is_active     | BOOLEAN     | set false to disable an account without deleting it |
| created_at    | DATETIME    |                                                |
| password_changed_at | DATETIME |                                             |

**sessions**

| column        | type        | notes                                          |
|---------------|-------------|------------------------------------------------|
| id_hash       | TEXT PK     | **SHA-256 of the session token**, never the token itself |
| user_id       | INTEGER FK  | → users.id, `ON DELETE CASCADE`                |
| created_at    | DATETIME    | for the absolute timeout                       |
| last_seen_at  | DATETIME    | for the idle timeout                           |
| expires_at    | DATETIME    | `created_at` + absolute lifetime               |
| ip            | TEXT        | for audit only                                 |
| user_agent    | TEXT        | for audit only                                 |

Storing only the hash means a copy of `harness.db` can't be used to take over
live sessions.

### Configuration (`config.py`)

```python
SESSION_COOKIE_NAME = "harness_session"
SESSION_IDLE_TIMEOUT_MIN = 60 * 8        # logged out after 8 h of inactivity
SESSION_ABSOLUTE_TIMEOUT_DAYS = 7        # must log in again after 7 days
COOKIE_SECURE = True                     # browsers accept Secure cookies on http://localhost
LOGIN_MAX_FAILURES = 5                   # per username + IP
LOGIN_LOCKOUT_MIN = 15
PASSWORD_MIN_LENGTH = 12
BCRYPT_ROUNDS = 12
```

### Login flow

1. `POST /api/auth/login` with JSON `{ "username", "password" }`.
2. Check the rate limit (below). If locked out, return `429`.
3. Look up the user. **If the user doesn't exist, still run `bcrypt.checkpw`
   against a fixed dummy hash**, so the response time doesn't reveal which
   usernames exist.
4. On failure, return the same `401 "Invalid username or password"` whether
   the username or the password was wrong. Record the failure.
5. On success:
   - delete any session ID the browser already sent (prevents session
     fixation)
   - create the token: `token = secrets.token_urlsafe(32)` (256 bits)
   - insert `sha256(token)` into `sessions`
   - set the cookie:
     ```python
     response.set_cookie(
         SESSION_COOKIE_NAME, token,
         httponly=True,          # JavaScript can't read it (XSS can't steal it)
         secure=COOKIE_SECURE,   # sent over HTTPS only (localhost is exempt)
         samesite="strict",      # never sent on requests from other sites
         max_age=SESSION_ABSOLUTE_TIMEOUT_DAYS * 86400,
         path="/",
     )
     ```
6. Return `{ "username": ... }`. The token is never in the response body.

### `get_current_user` dependency (runs on every protected request)

1. Read the cookie. If it's missing, return `401`.
2. Look up `sha256(cookie)` in `sessions`.
3. Reject the session, delete its row and return `401` if any of these is
   true: it has expired, it's idle past the timeout, the user is inactive, or
   the session was created before `users.password_changed_at`.
4. Update `last_seen_at`, at most once a minute to avoid a database write
   per request.
5. Return the user.

### Other endpoints

| Method | Path                         | Purpose                                                  |
|--------|------------------------------|----------------------------------------------------------|
| POST   | `/api/auth/login`            | see above                                                |
| POST   | `/api/auth/logout`           | delete this session row, clear the cookie                |
| POST   | `/api/auth/logout-all`       | delete all of this user's sessions                       |
| GET    | `/api/auth/me`               | current user; the UI calls this on load                  |
| POST   | `/api/auth/change-password`  | needs the current password; updates the hash, sets `password_changed_at`, deletes every other session |

### Protections checklist

- **Password storage:** bcrypt at cost 12. bcrypt only uses the first 72
  bytes of a password, so reject passwords longer than 72 bytes (UTF-8)
  instead of silently truncating them.
- **Password rules:** at least 12 characters. Allow any characters and
  passphrases. Don't force composition rules.
- **Brute force:** count failures per `(username, IP)` in memory (fine for
  one server process). After 5 failures, lock that pair for 15 minutes and
  return `429`. Log every failed login.
- **CSRF:** the cookie is `SameSite=Strict`. In addition, middleware rejects
  any `POST/PUT/PATCH/DELETE` whose `Origin` header isn't the app's own
  origin, and the API only accepts `Content-Type: application/json`. Plain
  HTML forms from other sites can't send that.
- **XSS:** the cookie is `httpOnly`. Render model output with
  `react-markdown` without `rehype-raw`, so HTML in agent replies is
  displayed as text and never run. Add a `Content-Security-Policy` header
  when serving the production build.
- **Session lifetime:** 8 h idle and 7 days absolute; logout deletes the row
  on the server.
- **Transport:** plain HTTP is acceptable only on `localhost`. On any other
  host, run behind HTTPS (for example Caddy or nginx) and keep
  `COOKIE_SECURE = True`.
- **Ownership:** every conversation query includes
  `WHERE user_id = :current_user`. Write one test per endpoint that user B
  gets `404` on user A's conversation.
- **Errors:** never return stack traces or password hashes. Never log
  passwords or session tokens.
- **Cleanup:** on startup, and then hourly, delete expired session rows.

### Sandbox and shared resources

Users share the server's OpenRouter and Tavily keys and the host
`workspace/` folder. For more than one trusted user:

- give each user their own workspace folder (`workspace/<user_id>/`)
  bind-mounted into their sandbox
- give each user their own `AGENTS.md`, or decide that memory is shared
  and write that down
- consider a per-user daily limit on model calls

### Frontend

- An `AuthProvider` calls `GET /api/auth/me` on load. If it returns `401`,
  show the `/login` page.
- `fetch` sends the cookie automatically: the Vite proxy makes the UI and the
  API the same origin. For the production build, serve the UI from FastAPI
  to keep it that way.
- A shared `apiFetch` wrapper sends the user to `/login` on any `401`. That
  includes the streaming request.
- Never store anything auth-related in `localStorage`.

---

## Phase 4: React frontend (`ui/`)

Create it with: `npm create vite@latest ui -- --template react-ts`

Suggested libraries:

- `react-markdown` + `remark-gfm` to render assistant replies
- `@tanstack/react-query` for conversation lists and loading
- Tailwind CSS (optional) for styling

`vite.config.ts` proxy, so the frontend calls `/api/...` with no CORS setup:

```ts
server: { proxy: { "/api": "http://127.0.0.1:8000" } }
```

### Components

| Component         | Responsibility                                                    |
|-------------------|-------------------------------------------------------------------|
| `Sidebar`         | conversation list, "New chat", rename/delete                      |
| `ChatView`        | message list for the open conversation, auto-scroll               |
| `MessageBubble`   | user / assistant message, markdown                                |
| `ToolCallCard`    | collapsible: tool name, arguments, result, duration, spinner while running |
| `Composer`        | textarea, send (Enter), disabled while a turn runs                |
| `StatusBar`       | step counter (`3 / 25`), budget-hit warning, errors               |
| `EndSessionButton`| calls `/end`, shows "Memory updated" or the error                 |

### Reading the stream

`EventSource` only supports GET, so read the POST response with `fetch`:

```ts
const res = await fetch(`/api/conversations/${id}/messages`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ content }),
});
const reader = res.body!.pipeThrough(new TextDecoderStream()).getReader();
let buffer = "";
while (true) {
  const { value, done } = await reader.read();
  if (done) break;
  buffer += value;
  const parts = buffer.split("\n\n");
  buffer = parts.pop()!;
  for (const part of parts) {
    if (part.startsWith("data: ")) handleEvent(JSON.parse(part.slice(6)));
  }
}
```

`handleEvent` updates state with a reducer: `tool_call` adds a pending
card, `tool_result` fills it in, and `assistant_message` adds the reply.

---

## Phase 5: polish (after v1 works)

- **Stop button:** a `POST /api/conversations/{id}/cancel` that sets a flag
  `AgentSession` checks between steps.
- **Settings page:** model picker and step budget, stored in a `settings`
  table in SQLite instead of `config.py`.
- **Memory viewer:** show and edit `workspace/AGENTS.md` in the UI.
- **RAG panel:** button to rebuild the index (`build_index()`), with corpus
  file count and last-built time.
- **Workspace browser:** list and view files in `workspace/`.
- **Production build:** `npm run build`, then serve `ui/dist` from FastAPI
  with `StaticFiles`, so it's one process on one port.

---

## Order of work (checklist)

- [ ] Phase 0: fix the consolidation call, orphan cleanup, and AGENTS.md loading
- [ ] Phase 1: `AgentSession` + events; CLI rewritten on top of it and still works
- [ ] Phase 1: sandbox per session (ContextVar)
- [ ] Phase 2: SQLAlchemy models, `repo.py`, `data/` in `.gitignore`
- [ ] Phase 2: CLI saves conversations to SQLite (a good test before the UI exists)
- [ ] Phase 3: FastAPI CRUD endpoints, test with `/docs` (Swagger UI)
- [ ] Phase 3: SSE streaming endpoint, test with `curl -N`
- [ ] Phase 3b: `users` + `sessions` tables, `create_user` command
- [ ] Phase 3b: login/logout/me, `get_current_user` on every route, Origin check
- [ ] Phase 3b: rate limiting, password change, tests that users can't open each other's conversations
- [ ] Phase 4: login page + `AuthProvider`
- [ ] Phase 4: Vite app, sidebar + chat + streaming tool cards
- [ ] Phase 4: end session → memory consolidation
- [ ] Phase 5: extras as needed

## Risks and notes

- **Security:** the agent can run shell commands (inside Docker) and calls
  paid APIs. Login (Phase 3b) is required. Even with login, keep the server
  on `127.0.0.1`, or behind HTTPS on a trusted network, until per-user
  workspaces exist.
- **API keys** stay in `.env` on the server. Never send them to the frontend.
- **Long tool calls** (bash timeout is 60 s) keep the SSE connection open.
  That's fine locally; behind a proxy, send a comment line (`: ping\n\n`)
  every ~15 s to keep the connection alive.
- **Cost:** each conversation re-sends its full history on every model call.
  Show a message count or token estimate in the UI.
