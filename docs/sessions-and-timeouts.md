# Sessions, presence and timeouts

What keeps a sign-in, a chat session and a container alive, and what ends them. The numbers are the defaults in [`config.py`](../backend/harness/config.py). For the rest of the harness, see [How the harness works](harness-flow.md).

1. [Three things called a session](#1-three-things-called-a-session)
2. [All the timeouts](#2-all-the-timeouts)
3. [The whole flow](#3-the-whole-flow)
4. [Presence: is the page open?](#4-presence-is-the-page-open)
5. [Activity: is the chat in use?](#5-activity-is-the-chat-in-use)
6. [The watcher: closing what is not used](#6-the-watcher-closing-what-is-not-used)
7. [The container: start and shutdown](#7-the-container-start-and-shutdown)
8. [The sign-in: 8 hours idle, 7 days at most](#8-the-sign-in-8-hours-idle-7-days-at-most)
9. [Backend start and stop](#9-backend-start-and-stop)
10. [What happens when](#10-what-happens-when)

The code blocks are copies. If one differs from the source file, the source file is right.

## 1. Three things called a session

| | Sign-in session | Live chat session | Container (sandbox) |
| --- | --- | --- | --- |
| What it is | A row in the database, matched by a cookie | An `AgentSession` object in the backend's memory | A Docker container |
| How many | One per browser sign-in | One per chat in use | At most one per live chat session |
| Starts | At login | At the first message | At the first command or browser action |
| Ends | Logout, 8 hours idle, or 7 days | 2 minutes without a page, or 5 minutes idle | With its live chat session, or on **End session** |
| What is lost | You must log in again | Nothing: the chat is in the database | Installed packages, the open browser page and its cookies |

## 2. All the timeouts

| Setting | Default | What it does |
| --- | --- | --- |
| `PRESENCE_INTERVAL_MS` | 20 seconds | How often an open page checks in. In [`App.tsx`](../frontend/src/App.tsx) |
| `SESSION_CHECK_INTERVAL_SEC` | 15 seconds | How often the backend looks for sessions to close |
| `UI_CLOSED_TIMEOUT_SEC` | 120 seconds | No check-in for this long means the page is closed |
| `SANDBOX_IDLE_TIMEOUT_SEC` | 5 minutes | Closes a chat with no activity, even if the page is open |
| `SESSION_IDLE_TIMEOUT_MIN` | 8 hours | Signs the user out after no activity |
| `SESSION_ABSOLUTE_TIMEOUT_DAYS` | 7 days | Signs the user out, active or not |
| `SANDBOX_STARTUP_TIMEOUT` | 30 seconds | How long a new container may take to start |
| `BASH_TIMEOUT` | 60 seconds | How long one command may run in the container |

- Closing happens at the next check, so it can come up to about 15 seconds after the timeout.
- Keep `UI_CLOSED_TIMEOUT_SEC` at 120 or more. Browsers may let a hidden tab check in only once a minute.

## 3. The whole flow

```mermaid
flowchart TD
    page["Open page"] -->|"every 20 s<br/>POST /api/presence"| seen["_last_presence<br/>per user"]
    message["Message, end of a reply,<br/>or live browser view"] -->|"mark_used()"| used["_last_used<br/>per chat"]

    watch["watch_sessions()<br/>every 15 s"] --> work{"Is the agent<br/>working?"}
    work -->|"Yes"| keep["Keep the session"]
    work -->|"No"| closed{"No check-in<br/>for 120 s?"}
    closed -->|"Yes"| close["Forget the live session,<br/>stop its container"]
    closed -->|"No"| idle{"Chat idle<br/>for 5 min?"}
    idle -->|"Yes"| close
    idle -->|"No"| keep

    seen -.-> closed
    used -.-> idle
    close --> next["The next message loads the chat<br/>from the database"]
```

Presence belongs to the **user**: one open tab counts for all their chats. Activity belongs to the **chat**: using one chat does not keep another one alive.

## 4. Presence: is the page open?

```mermaid
sequenceDiagram
    participant Page as App.tsx
    participant Client as api.ts
    participant Route as routes_chat.py
    participant Auth as auth.py
    participant Runtime as runtime.py

    Page->>Client: sendPresence()
    Client->>Route: POST /api/presence, with the cookie
    Route->>Auth: get_presence_user()
    Auth-->>Route: The user (or 401)
    Route->>Runtime: note_presence(user.id)
    Runtime->>Runtime: Save the time in _last_presence
    Route-->>Page: ok
```

The page checks in when the user signs in or the page loads, every 20 seconds, and when the tab is hidden or shown. There is no "page closed" message: the check-ins just stop.

[`App.tsx`](../frontend/src/App.tsx)

```ts
useEffect(() => {
  if (!username) return;
  const report = () => {
    // A missed call is fine; the next one makes up for it.
    sendPresence().catch(() => undefined);
  };
  report();
  const timer = setInterval(report, PRESENCE_INTERVAL_MS);
  // Browsers slow timers down in hidden tabs, so also report on return.
  document.addEventListener("visibilitychange", report);
  return () => {
    clearInterval(timer);
    document.removeEventListener("visibilitychange", report);
  };
}, [username]);
```

[`api.ts`](../frontend/src/api.ts)

```ts
export function sendPresence() {
  return sendToApi<{ ok: boolean }>("/api/presence", { method: "POST" });
}
```

[`routes_chat.py`](../backend/routes_chat.py)

```python
@router.post("/presence")
def presence(user: User = Depends(get_presence_user)) -> dict:
    """The open page calls this every few seconds. See close_unused_sessions."""
    note_presence(user.id)
    return {"ok": True}
```

[`runtime.py`](../backend/runtime.py)

```python
def note_presence(user_id: int) -> None:
    """Record that this user has the page open right now."""
    _last_presence[user_id] = time.time()
```

## 5. Activity: is the chat in use?

`mark_used()` restarts a chat's 5 minutes. It is called:

- when a message arrives, in `get_live_session()`,
- when the reply ends, in `start_turn()`, so a long reply does not use up the 5 minutes,
- while the live browser view is open, in `browser_screen()`.

An open page does not call it. Reading a chat without sending anything lets its container close after 5 minutes.

[`runtime.py`](../backend/runtime.py)

```python
def mark_used(conversation_id: str) -> None:
    if conversation_id in _sessions:
        _last_used[conversation_id] = time.time()
```

```python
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
```

"The agent is working" means that the chat's lock is held. `start_turn()` takes the lock before the reply and releases it at the end, also after an error.

```python
def is_running(conversation_id: str) -> bool:
    """True while the agent is working on a turn in this conversation."""
    lock = _locks.get(conversation_id)
    return lock is not None and lock.locked()
```

[`turns.py`](../backend/turns.py), inside `start_turn()`

```python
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
```

## 6. The watcher: closing what is not used

`watch_sessions()` runs for as long as the backend does. If more than 75 seconds passed since its last check, the computer was probably asleep, so it first counts every user as just seen. Otherwise waking the computer would close chats whose page is still open. The 5-minute limit still applies.

[`runtime.py`](../backend/runtime.py)

```python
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
```

```python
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
```

```python
def _page_closed(user_id: int, now: float) -> bool:
    return now - _last_presence.get(user_id, 0) >= UI_CLOSED_TIMEOUT_SEC
```

```python
def _forget_session(conversation_id: str) -> AgentSession | None:
    _locks.pop(conversation_id, None)
    _last_used.pop(conversation_id, None)
    _owners.pop(conversation_id, None)
    return _sessions.pop(conversation_id, None)
```

MCP connections follow the same rules, but per user: they stay while any of the user's chats is working.

```python
def _close_unused_mcp(now: float) -> None:
    """Same rules as for sessions, but MCP connections belong to a user, not a chat."""
    working = {owner for chat, owner in _owners.items() if is_running(chat)}
    for user_id, last_used in mcp_client.connected_users().items():
        idle = now - last_used >= SANDBOX_IDLE_TIMEOUT_SEC
        if user_id not in working and (_page_closed(user_id, now) or idle):
            mcp_client.disconnect_user(user_id)
```

## 7. The container: start and shutdown

```mermaid
flowchart TD
    command["First command or<br/>browser action"] --> start["Sandbox.start()"]
    start --> run["Container running"]

    watcher["close_unused_sessions()<br/>page closed or idle"] --> stopSession["AgentSession.stop_sandbox()"]
    ended["End session"] --> stopSession
    drop["drop_live_session()<br/>clear or delete the chat,<br/>backend stops"] --> stopSession
    stopSession --> stop["Sandbox.stop()"]
    run -.-> stop
    stop --> remove["_remove_container()<br/>docker stop, up to 5 s,<br/>then remove"]
```

A new `Sandbox` object does not touch Docker. `execute()` calls `start()`, which does nothing if the container is already there. A stopped `Sandbox` never starts again; the chat gets a new one.

[`docker_sandbox.py`](../backend/harness/sandbox/docker_sandbox.py)

```python
def start(self) -> None:
    """Start the container, unless it is already there.

    Raises SandboxUnavailable if that is not possible. The next call tries
    again, so the user can start Docker and carry on in the same chat.
    """
    with self._lock:
        if self._closed:
            raise SandboxUnavailable("This chat's sandbox was closed.")
        if self._container is not None:
            return
        try:
            client = docker.from_env()
        except DockerException as e:
            raise SandboxUnavailable(
                "Docker is not running, so commands and the browser are not "
                "available. The file, git and other tools still work. If the "
                "task needs a command, ask the user to start Docker."
            ) from e
        try:
            self._create_container(client)
        except Exception as e:
            self._remove_container()
            raise SandboxUnavailable(f"The sandbox could not start: {e}") from e
```

```python
def stop(self) -> None:
    """Stop and remove the container, if one was started."""
    with self._lock:
        self._closed = True
        self._remove_container()
```

```python
def _remove_container(self) -> None:
    if self._container is None:
        return  # never started, nothing to clean up

    try:
        self._container.stop(timeout=5)
    except DockerException:
        # If stop fails, force removal below will still get it.
        pass

    try:
        self._container.remove(force=True, v=True)
    except NotFound:
        # Already gone somehow. Fine.
        pass
    except APIError as error:
        # 409: another request is already removing it, e.g. a double click.
        if error.status_code != 409:
            raise

    self._container = None
```

[`agent.py`](../backend/harness/agent.py)

```python
def stop_sandbox(self) -> None:
    """Stop this chat's container, if it has one. The next command starts a new one."""
    sandbox, self.sandbox = self.sandbox, None
    if sandbox is not None:
        sandbox.stop()
```

[`runtime.py`](../backend/runtime.py)

```python
def drop_live_session(conversation_id: str) -> None:
    live = _forget_session(conversation_id)
    if live is not None:
        live.request_cancel()
        live.stop_sandbox()
```

Deleting a chat does not wait for the agent: it cancels the reply and stops the container. **End session** and `/clear` are refused while the agent is working.

## 8. The sign-in: 8 hours idle, 7 days at most

```mermaid
flowchart TD
    request["Request with the cookie"] --> row{"Session in<br/>the database?"}
    row -->|"No"| out["401: the page shows the login"]
    row -->|"Yes"| valid{"Over 7 days old, idle over 8 hours,<br/>user disabled, or password<br/>changed since?"}
    valid -->|"Yes"| remove["Delete the session"] --> out
    valid -->|"No"| touch{"Presence<br/>request?"}
    touch -->|"Yes"| ok["Continue"]
    touch -->|"No"| save["Update last_seen_at,<br/>at most once a minute"] --> ok
```

Every signed-in request restarts the 8 hours, except presence (`touch=False`). So a page that is only left open is signed out in the end. Some parts of the page do send normal requests by themselves, for example the open **Browser** panel every 2 seconds, and those count as activity.

[`auth.py`](../backend/auth.py)

```python
def get_current_user(request: Request) -> User:
    return _signed_in_user(request, touch=True)
```

```python
def get_presence_user(request: Request) -> User:
    """Like get_current_user, but an open page alone does not postpone the idle logout."""
    return _signed_in_user(request, touch=False)
```

```python
def _signed_in_user(request: HTTPConnection, *, touch: bool) -> User:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    row = repo.get_auth_session(hash_token(token))
    if row is None:
        raise HTTPException(status_code=401, detail="Not authenticated")

    now = _utcnow()
    expired = now >= _as_utc(row.expires_at)
    idle = now - _as_utc(row.last_seen_at) > timedelta(minutes=SESSION_IDLE_TIMEOUT_MIN)
    user = row.user
    inactive = user is None or not user.is_active
    stale_password = (
        user is not None
        and _as_utc(row.created_at) < _as_utc(user.password_changed_at)
    )
    if expired or idle or inactive or stale_password:
        repo.delete_auth_session(row.id_hash)
        raise HTTPException(status_code=401, detail="Not authenticated")

    if touch and now - _as_utc(row.last_seen_at) >= timedelta(minutes=1):
        repo.touch_auth_session(row.id_hash)
    return user
```

After a 401, `apiFetch()` in [`api.ts`](../frontend/src/api.ts) sends the `harness:unauthorized` event. [`auth.tsx`](../frontend/src/auth.tsx) then clears the username, which shows the login and stops the presence timer.

```ts
useEffect(() => {
  const onUnauthorized = () => setUsername(null);
  window.addEventListener("harness:unauthorized", onUnauthorized);
  return () => window.removeEventListener("harness:unauthorized", onUnauthorized);
}, []);
```

## 9. Backend start and stop

At the start, the backend removes containers left by a crash and starts two background tasks: the watcher, and an hourly cleanup of sign-ins older than 7 days. When it stops normally, it closes all containers and MCP connections.

[`app.py`](../backend/app.py)

```python
@asynccontextmanager
async def lifespan(_app: FastAPI):
    load_dotenv()
    tracing.setup()
    init_db()
    ensure_default_admin()
    repo.delete_expired_sessions()
    cleanup_orphans()
    tasks = [asyncio.create_task(_hourly_cleanup()), asyncio.create_task(watch_sessions())]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()
        stop_all_sandboxes()
        mcp_client.disconnect_all()
        tracing.flush()
```

```python
async def _hourly_cleanup() -> None:
    while True:
        await asyncio.sleep(3600)
        repo.delete_expired_sessions()
```

Starting the backend or the CLI removes **every** harness container, including ones the other is using.

## 10. What happens when

| You do this | Live chat session and container | Sign-in |
| --- | --- | --- |
| Close the last tab | Close after about 2 minutes | Stays, until 8 hours idle |
| Close the tab while the agent works | The reply finishes and is saved, then they close | Stays, until 8 hours idle |
| Leave the page open, send nothing | Close after 5 minutes | Ends after 8 hours, unless the page sends other requests |
| Switch to another tab | Same as leaving the page open | Same as leaving the page open |
| Log out | Close after about 2 minutes, if no other page is signed in | Ends now |
| Click **End session** | The container closes now, the live session later | Stays |
| Use `/clear` or delete the chat | Close now | Stays |
| Stop the backend | Close now | Stays, it is in the database |
| Put the computer to sleep | On waking, the page gets 2 minutes to check in. A chat idle for 5 minutes closes | Sleep counts as idle time |
