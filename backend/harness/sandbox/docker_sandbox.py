"""Sandbox: a Docker container wrapper managing its lifecycle for the harness.

Owns the container. Exposes an execute() method for running commands inside.
The bash tool asks the sandbox to run things; the sandbox knows Docker; the
bash tool stays Docker-unaware.
"""

import secrets
import threading
import uuid
import docker
from docker.errors import APIError, DockerException, NotFound
from docker.types import Mount

from backend.harness.tools.filesystem import WORKSPACE
from backend.harness.config import (
    BROWSER_MODE,
    SANDBOX_IMAGE,
    SANDBOX_WORKSPACE_PATH,
    SANDBOX_STARTUP_TIMEOUT,
    SANDBOX_CONTAINER_PREFIX,
    BASH_TIMEOUT,
)


class SandboxUnavailable(RuntimeError):
    """The sandbox cannot run commands. The message is meant for the agent."""


# Where the full browser's screen is served inside the container (browser.py).
VNC_PORT = "5900/tcp"


class Sandbox:
    """Owns a Docker container for the agent's session.

    Lifecycle:
    - execute(command) — run a shell command inside the container, return
      the combined output plus exit code. The first call starts the container.
    - start() — create and start the container now. Usually not needed.
    - stop() — stop and remove the container, if there is one. Final: a
      stopped sandbox does not start again.

    Use as a context manager where possible so teardown is guaranteed:

        with Sandbox() as sb:
            sb.execute("ls")
            ...

    Or call start()/stop() explicitly for cases where a context manager
    isn't the right shape (e.g., the agent's main loop in agent.py).
    """

    def __init__(self) -> None:
        # Nothing touches Docker here, so a chat works while Docker is off.
        self._container = None  # set by start()
        self._closed = False
        self._lock = threading.Lock()  # stop() can come from another thread
        self.browser_mode = BROWSER_MODE  # for the next page the agent opens
        self.vnc_password = secrets.token_urlsafe(6)  # VNC reads 8 characters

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

    def _create_container(self, client) -> None:
        """Create and start a fresh container with the workspace bind-mounted.

        Orphan cleanup is a separate call (`cleanup_orphans`) that should
        run once at process startup. Doing it here would kill every other
        live sandbox when a second conversation starts.
        """
        # Step 1: create and start the container with the workspace bind-mounted.
        # detach=True runs it in the background; without this the call would
        # block. tty=True keeps the container alive after startup (otherwise
        # a container with no active process exits immediately).
        self._container = client.containers.run(
            image=SANDBOX_IMAGE,
            # The prefix lets cleanup_orphans() find leftovers after a crash.
            name=f"{SANDBOX_CONTAINER_PREFIX}{uuid.uuid4().hex[:8]}",
            command="sleep infinity",  # keeps the container running
            detach=True,
            tty=True,
            init=True,  # clears up finished browser processes
            shm_size="1g",  # Chromium crashes on big pages with the 64 MB default
            working_dir=SANDBOX_WORKSPACE_PATH,
            environment={"VNC_PASSWORD": self.vnc_password},
            # A free port that only this computer can reach. Nothing answers on
            # it until the full browser starts.
            ports={VNC_PORT: ("127.0.0.1", None)},
            volumes={
                str(WORKSPACE): {
                    "bind": SANDBOX_WORKSPACE_PATH,
                    "mode": "rw",
                },
            },
            # npm installs into the workspace, which is shared with the host.
            # A private volume over node_modules keeps the packages in the
            # sandbox; it is deleted together with the container (v=True below).
            mounts=[
                Mount(
                    target=f"{SANDBOX_WORKSPACE_PATH}/node_modules",
                    source=None,
                    type="volume",
                ),
            ],
        )

        # Step 3: wait for the container to reach the "running" state. Docker
        # is usually fast (sub-second), but on first pull of an image or on
        # a slow daemon it can take longer.
        self._wait_for_running()

    def execute(self, command: str) -> tuple[int, str, str]:
        """Execute a shell command inside the running container.

        Returns (exit_code, stdout, stderr). Times out if the command runs
        longer than BASH_TIMEOUT seconds.
        """
        self.start()

        # Wrap the command in `timeout N bash -c "..."` so the container's
        # own `timeout` utility handles it — that way the container itself
        # kills a hung process, not Python.
        wrapped = f'timeout {BASH_TIMEOUT} bash -c {_shell_quote(command)}'

        # exec_run returns an ExecResult with exit_code and output.
        # We ask for separate stdout/stderr streams via demux=True so the
        # bash tool can combine them however it wants.
        result = self._container.exec_run(
            wrapped,
            demux=True,
            workdir=SANDBOX_WORKSPACE_PATH,
        )

        exit_code = result.exit_code
        stdout_bytes, stderr_bytes = result.output
        stdout = (stdout_bytes or b"").decode("utf-8", errors="replace")
        stderr = (stderr_bytes or b"").decode("utf-8", errors="replace")

        return exit_code, stdout, stderr

    def vnc_address(self) -> tuple[str, int] | None:
        """Where to watch the full browser, or None when it is not open."""
        container = self._container
        if container is None:
            return None
        try:
            processes = container.top()["Processes"] or []
            # The headless build has another name, chrome-headless-shell.
            if not any("/chrome --remote-debugging-port=" in " ".join(p) for p in processes):
                return None
            container.reload()
            binding = container.ports[VNC_PORT][0]
        except (DockerException, KeyError, IndexError, TypeError):
            return None  # it is closing
        return binding["HostIp"], int(binding["HostPort"])

    def stop(self) -> None:
        """Stop and remove the container, if one was started."""
        with self._lock:
            self._closed = True
            self._remove_container()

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

    @staticmethod
    def cleanup_orphans() -> None:
        """Remove leftover containers from prior crashed sessions.

        Call once at process startup (CLI or server), never from start().
        """
        client = docker.from_env()
        orphans = client.containers.list(
            all=True,
            filters={"name": SANDBOX_CONTAINER_PREFIX},
        )

        for orphan in orphans:
            try:
                orphan.remove(force=True, v=True)
            except DockerException:
                # A concurrent process might be cleaning it up; ignore.
                pass

    def _wait_for_running(self) -> None:
        """Block until the container's state is 'running', up to the timeout."""
        import time
        deadline = time.time() + SANDBOX_STARTUP_TIMEOUT

        while time.time() < deadline:
            self._container.reload()  # refresh state from Docker
            if self._container.status == "running":
                return
            time.sleep(0.1)

        raise RuntimeError(
            f"Container {self._container_name} did not reach 'running' state "
            f"within {SANDBOX_STARTUP_TIMEOUT}s (current: {self._container.status})"
        )

    def __enter__(self) -> "Sandbox":
        self.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.stop()


def _shell_quote(s: str) -> str:
    """Quote a string for safe interpolation into a shell command.

    We use single-quotes and escape any single-quote in the string itself
    by ending the quote, adding an escaped ', and reopening the quote.
    """
    return "'" + s.replace("'", "'\\''") + "'"