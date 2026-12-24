"""MCP client: connects to the user's MCP servers and offers their tools.

Two kinds of server:
- "url": an HTTP server. The backend connects to it directly.
- "command": a program such as `npx -y some-server`. It runs in a container of
  its own, so nothing is installed on this computer, and the agent's shell
  cannot read the server's API keys. The workspace is mounted at /workspace.

The MCP library is async and the agent is not, so all connections live on one
event loop in a background thread. Each has a task that opens it, waits, and
closes it, because the library wants that done from a single task.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import shlex
import tempfile
import threading
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import docker
from docker.errors import DockerException
from mcp import (
    Client,
    ConnectionClosedError,
    MCPError,
    SessionNotFoundError,
    StdioServerParameters,
    stdio_client,
)
from mcp.client.sse import sse_client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

from backend.harness.config import (
    MCP_CALL_TIMEOUT_SEC,
    MCP_CONNECT_TIMEOUT_SEC,
    MCP_MAX_TOOLS,
    SANDBOX_CONTAINER_PREFIX,
    SANDBOX_IMAGE,
    SANDBOX_WORKSPACE_PATH,
    WORKSPACE,
)
from backend.harness.context.offloader import maybe_offload

TOOL_PREFIX = "mcp__"


@dataclass(frozen=True)
class McpServer:
    id: int
    user_id: int
    name: str
    kind: str  # "url" or "command"
    target: str  # the URL or the command line
    secrets: dict[str, str] = field(repr=False)  # HTTP headers or environment variables
    enabled: bool = True


class _Connection:
    def __init__(self, server: McpServer) -> None:
        self.server = server
        self.status = "connecting"  # then "connected" or "error"
        self.error = ""
        self.tools: list = []
        self.http_status = 0  # of the last HTTP response
        self.client: Client | None = None
        self.settled = threading.Event()  # set when no longer "connecting"
        self.stop = asyncio.Event()
        self.closed = threading.Event()


_loop: asyncio.AbstractEventLoop | None = None
_lock = threading.Lock()
_connections: dict[int, _Connection] = {}
_last_used: dict[int, float] = {}  # by user id


def _get_loop() -> asyncio.AbstractEventLoop:
    global _loop
    if _loop is None:
        _loop = asyncio.new_event_loop()
        threading.Thread(target=_loop.run_forever, name="mcp", daemon=True).start()
    return _loop


# --- Connecting ---


def connect(server: McpServer) -> _Connection:
    """Return the server's connection, starting one if there is none that works."""
    with _lock:
        _last_used[server.user_id] = time.time()
        connection = _connections.get(server.id)
        if connection is None or connection.status == "error":
            connection = _connections[server.id] = _Connection(server)
            asyncio.run_coroutine_threadsafe(_serve(connection), _get_loop())
        return connection


def disconnect(server_id: int) -> _Connection | None:
    """Start closing a connection, if there is one."""
    with _lock:
        connection = _connections.pop(server_id, None)
        if connection is not None:
            _get_loop().call_soon_threadsafe(connection.stop.set)
        return connection


def disconnect_user(user_id: int) -> None:
    for connection in list(_connections.values()):
        if connection.server.user_id == user_id:
            disconnect(connection.server.id)


def disconnect_all() -> None:
    closing = [disconnect(server_id) for server_id in list(_connections)]
    deadline = time.time() + 10
    for connection in closing:
        if connection is not None:
            connection.closed.wait(max(0, deadline - time.time()))


def connected_users() -> dict[int, float]:
    """Users with open connections, and when each last used one."""
    return {
        connection.server.user_id: _last_used.get(connection.server.user_id, 0)
        for connection in list(_connections.values())
    }


def state(server: McpServer) -> dict:
    """What to show in the UI for this server."""
    connection = _connections.get(server.id)
    if not server.enabled:
        return {"status": "off", "error": "", "tools": []}
    if connection is None:
        return {"status": "waiting", "error": "", "tools": []}
    return {
        "status": connection.status,
        "error": connection.error,
        "tools": [
            {"name": tool.name, "description": (tool.description or "").strip()}
            for tool in connection.tools
        ],
    }


async def _serve(connection: _Connection) -> None:
    log = tempfile.TemporaryFile("w+", encoding="utf-8", errors="replace")
    stopping = asyncio.create_task(connection.stop.wait())
    opening = asyncio.create_task(_hold_open(connection, log))
    try:
        # Turning a server off must also work while it is still connecting.
        await asyncio.wait({stopping, opening}, return_when=asyncio.FIRST_COMPLETED)
        if not opening.done() and connection.status == "connecting":
            opening.cancel()
        await opening
    except asyncio.CancelledError:
        pass
    except BaseException as error:  # the library raises exception groups
        connection.error = _explain(error, log, connection.http_status)
        connection.status = "error"
    finally:
        stopping.cancel()
        log.close()
        connection.client = None
        connection.settled.set()
        connection.closed.set()


async def _hold_open(connection: _Connection, log) -> None:
    async with asyncio.timeout(MCP_CONNECT_TIMEOUT_SEC) as limit:
        async with _transport(connection, log) as transport:
            async with Client(transport, read_timeout_seconds=MCP_CONNECT_TIMEOUT_SEC) as client:
                tools, cursor = [], None
                while True:
                    page = await client.list_tools(cursor=cursor)
                    tools += page.tools
                    cursor = page.next_cursor
                    if not cursor:
                        break
                limit.reschedule(None)  # connected; the limit was only for that
                connection.client, connection.tools = client, tools
                connection.status = "connected"
                connection.settled.set()
                await connection.stop.wait()


@asynccontextmanager
async def _transport(connection: _Connection, log):
    server = connection.server
    if server.kind == "command":
        async with _container_transport(server, log) as transport:
            yield transport
    elif urlsplit(server.target).path.rstrip("/").endswith("/sse"):
        def client(**options):
            return _watched(create_mcp_http_client(**options), connection)

        # The older protocol.
        yield sse_client(server.target, headers=server.secrets, httpx_client_factory=client)
    else:
        async with _watched(create_mcp_http_client(headers=server.secrets), connection) as http:
            yield streamable_http_client(
                server.target, http_client=http, keep_open_on_network_error=True
            )


def _watched(http, connection: _Connection):
    """Remember the HTTP status, which the library's errors leave out."""

    async def note(response) -> None:
        connection.http_status = response.status_code

    http.event_hooks = {"request": [], "response": [note]}
    return http


@asynccontextmanager
async def _container_transport(server: McpServer, log):
    # The prefix lets cleanup_orphans() find leftovers after a crash.
    name = f"{SANDBOX_CONTAINER_PREFIX}mcp-{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory(prefix="harness-mcp-") as folder:
        # A file, so keys do not appear in this computer's process list.
        env_file = Path(folder) / "env"
        env_file.write_text(
            "".join(f"{key}={value}\n" for key, value in server.secrets.items()),
            encoding="utf-8",
            newline="\n",
        )
        args = [
            "run", "--rm", "--interactive", "--init", "--name", name,
            "--env-file", str(env_file),
            "--mount", f"type=bind,source={WORKSPACE},target={SANDBOX_WORKSPACE_PATH}",
            "--workdir", SANDBOX_WORKSPACE_PATH,
            SANDBOX_IMAGE, *shlex.split(server.target),
        ]
        try:
            yield stdio_client(StdioServerParameters(command="docker", args=args), errlog=log)
        finally:
            await asyncio.shield(asyncio.to_thread(_remove_container, name))


def _remove_container(name: str) -> None:
    try:
        docker.from_env().containers.get(name).remove(force=True)
    except DockerException:
        pass  # normally it has already exited and removed itself


def _explain(error: BaseException, log, http_status: int) -> str:
    """One readable line for the UI, with the program's own last words if any."""
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    if isinstance(error, TimeoutError):
        text = f"No answer within {MCP_CONNECT_TIMEOUT_SEC} seconds."
    elif http_status in (401, 403):
        text = (
            f"The server refused access (HTTP {http_status}). Remove it and add it again with a "
            "valid API key. Servers that need a browser sign-in are not supported."
        )
    elif http_status >= 400:
        text = f"The server answered with HTTP status {http_status}. Check the URL."
    else:
        text = str(error).strip() or type(error).__name__
    log.seek(0)
    output = log.read().strip()
    if output:
        text += "\n" + output[-600:]
    return text


# --- Tools for one user's chats ---


class UserMcpTools:
    """The MCP tools of one user, in the form the agent loop needs."""

    def __init__(self, user_id: int, load_servers) -> None:
        self.user_id = user_id
        self._load_servers = load_servers  # () -> the user's enabled servers
        self._tools: dict[str, tuple[McpServer, str]] = {}
        self.schemas: list[dict] = []

    def prepare(self) -> str:
        """Connect to the enabled servers. Returns a note about problems, or ""."""
        self._tools, self.schemas = {}, []
        problems = []
        connections = [connect(server) for server in self._load_servers()]
        deadline = time.time() + MCP_CONNECT_TIMEOUT_SEC + 5
        for connection in connections:
            server = connection.server
            connection.settled.wait(max(0, deadline - time.time()))
            if connection.status != "connected":
                problems.append(f"MCP server {server.name} is not available. See Workspace, MCP.")
                continue
            for tool in connection.tools:
                if len(self.schemas) >= MCP_MAX_TOOLS:
                    problems.append(
                        f"Only the first {MCP_MAX_TOOLS} MCP tools are used. Turn off a server you do not need."
                    )
                    return " ".join(problems)
                self._add(server, tool)
        return " ".join(problems)

    def _add(self, server: McpServer, tool) -> None:
        name = tool_name(server.name, tool.name)
        self._tools[name] = (server, tool.name)
        parameters = {k: v for k, v in tool.input_schema.items() if k != "$schema"}
        parameters.setdefault("properties", {})
        self.schemas.append({
            "type": "function",
            "function": {
                "name": name,
                "description": (tool.description or tool.name).strip()[:1024],
                "parameters": parameters,
            },
        })

    def call(self, name: str, arguments: dict) -> str:
        if name not in self._tools:
            return "[mcp error] This tool is not available now. Its MCP server is off, removed, or not connected."
        server, original = self._tools[name]
        try:
            # It may have been turned off since this reply started.
            if all(current.id != server.id for current in self._load_servers()):
                return f"[mcp error] The user turned off the MCP server {server.name}."
            return maybe_offload(name, _call(server, original, arguments))
        except Exception as error:
            return f"[mcp error] {_first(error)}"


def tool_name(server: str, tool: str) -> str:
    """A name every model accepts: letters, digits, _ and -, at most 64 long."""
    name = TOOL_PREFIX + re.sub(r"[^A-Za-z0-9_-]", "_", f"{server}__{tool}")
    if len(name) > 64 or name != f"{TOOL_PREFIX}{server}__{tool}":
        # Changed names could clash, so make them unique.
        name = f"{name[:57]}_{hashlib.sha256(f'{server}/{tool}'.encode()).hexdigest()[:6]}"
    return name


def _first(error: BaseException) -> str:
    while isinstance(error, BaseExceptionGroup):
        error = error.exceptions[0]
    return str(error) or type(error).__name__


def _call(server: McpServer, tool: str, arguments: dict) -> str:
    for attempt in (1, 2):
        connection = connect(server)
        connection.settled.wait(MCP_CONNECT_TIMEOUT_SEC + 5)
        client = connection.client
        if client is None:
            raise RuntimeError(f"Could not connect to {server.name}. {connection.error}".strip())
        future = asyncio.run_coroutine_threadsafe(
            client.call_tool(tool, arguments, read_timeout_seconds=MCP_CALL_TIMEOUT_SEC), _get_loop()
        )
        try:
            return result_text(future.result(MCP_CALL_TIMEOUT_SEC + 10))
        except SessionNotFoundError:
            # The server forgot us before doing anything, so trying again is safe.
            disconnect(server.id)
            if attempt == 2:
                raise
        except ConnectionClosedError:
            # Not repeated: the server may already have acted on the request.
            disconnect(server.id)
            raise
        except MCPError:
            raise  # the server answered with an error; the connection is fine
        except Exception:
            future.cancel()
            disconnect(server.id)
            raise
        finally:
            _last_used[server.user_id] = time.time()
    raise AssertionError("unreachable")


def result_text(result) -> str:
    parts = []
    for block in result.content:
        if block.type == "text":
            parts.append(block.text)
        elif block.type == "resource" and getattr(block.resource, "text", None) is not None:
            parts.append(block.resource.text)
        elif block.type == "resource_link":
            parts.append(f"[resource: {block.uri}]")
        else:
            parts.append(f"[{block.type} not shown: this agent reads text only]")
    if not parts and result.structured_content is not None:
        parts.append(json.dumps(result.structured_content, ensure_ascii=False))
    text = "\n".join(parts) or "(no output)"
    return f"[mcp error] {text}" if result.is_error else text


# --- Checking what the user typed ---


def check_server(name: str, kind: str, target: str, secrets: dict[str, str]) -> str | None:
    """Return what is wrong with a new server, or None."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,23}", name):
        return "Use 1 to 24 letters, digits or dashes for the name."
    if kind == "url":
        try:
            parts = urlsplit(target)
            valid = parts.scheme in ("http", "https") and bool(parts.hostname)
        except ValueError:
            valid = False
        if not valid:
            return "The URL must start with http:// or https://."
        key_pattern, what = r"[A-Za-z0-9!#$%&'*+.^_`|~-]+", "header"
    elif kind == "command":
        try:
            if not shlex.split(target):
                return "Enter the command that starts the server."
        except ValueError:
            return "The command has a quote that is not closed."
        key_pattern, what = r"[A-Za-z_][A-Za-z0-9_]*", "environment variable"
    else:
        return "The type must be url or command."
    for key, value in secrets.items():
        if not re.fullmatch(key_pattern, key):
            return f"'{key[:40]}' is not a valid {what} name."
        if "\n" in value or "\r" in value:
            return f"The value of {key} must be on one line."
        if kind == "url" and not value.isascii():
            return f"The value of {key} may only have plain English characters."
    return None
