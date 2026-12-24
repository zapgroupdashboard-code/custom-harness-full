"""The container starts at the first command, so a chat works without Docker."""

from __future__ import annotations

import threading
from types import SimpleNamespace as Obj

import pytest
from docker.errors import DockerException

from backend.harness.core.session import AgentSession
from backend.harness.sandbox import Sandbox, SandboxUnavailable, docker_sandbox
from backend.harness.tools import registry


class FakeDocker:
    """Stands in for the Docker client and for the one container it makes."""

    def __init__(self) -> None:
        self.on = True
        self.status = "running"
        self.started = 0
        self.removed = 0
        self.containers = self

    def from_env(self):
        if not self.on:
            raise DockerException("no daemon")
        return self

    def run(self, **_):
        self.started += 1
        return self

    def exec_run(self, command, **_):
        return Obj(exit_code=0, output=(b"hello", b""))

    def reload(self) -> None:
        pass

    def stop(self, **_) -> None:
        pass

    def remove(self, **_) -> None:
        self.removed += 1


@pytest.fixture()
def docker(monkeypatch) -> FakeDocker:
    fake = FakeDocker()
    monkeypatch.setattr(docker_sandbox.docker, "from_env", fake.from_env)
    return fake


def _session(*replies) -> AgentSession:
    """A chat whose model gives these replies: text, or (tool, arguments)."""

    def message(reply):
        if isinstance(reply, str):
            return Obj(content=reply, tool_calls=None)
        call = Obj(id="1", type="function", function=Obj(name=reply[0], arguments=reply[1]))
        return Obj(content="", tool_calls=[call])

    queue = [Obj(choices=[Obj(message=message(r))], usage=None) for r in replies]
    return AgentSession(None, Obj(chat=Obj(send=lambda **_: queue.pop(0))))


def _run(session: AgentSession, text: str = "hi") -> list:
    events = list(session.send(text))
    assert not [e.message for e in events if e.type == "error"]
    return [e.result for e in events if e.type == "tool_result"]


def test_chat_and_files_start_no_container(docker) -> None:
    session = _session(("list", '{"path": "."}'), "done")
    assert len(_run(session)) == 1
    session.stop_sandbox()
    assert (docker.started, docker.removed) == (0, 0)


def test_first_command_starts_one_container(docker) -> None:
    session = _session(("bash", '{"command": "echo hello"}'), "a", ("bash", '{"command": "ls"}'), "b")
    assert _run(session) == ["hello"]
    assert _run(session) == ["hello"]
    assert docker.started == 1
    session.stop_sandbox()
    assert docker.removed == 1


def test_browser_starts_the_container(docker) -> None:
    assert _run(_session(("browser_read", "{}"), "done")) == ["hello"]
    assert docker.started == 1


def test_refused_command_starts_nothing(docker, monkeypatch) -> None:
    monkeypatch.setattr("backend.harness.tools.bash.DENY_LIST", {"rm"})
    assert "[policy]" in _run(_session(("bash", '{"command": "rm x"}'), "done"))[0]
    assert docker.started == 0


def test_docker_off_then_on_in_the_same_chat(docker) -> None:
    docker.on = False
    session = _session("hello", ("bash", '{"command": "ls"}'), "a", ("browser_read", "{}"), "b",
                       ("bash", '{"command": "ls"}'), "c")
    assert _run(session) == []
    assert _run(session)[0].startswith("[bash error] Docker is not running")
    assert _run(session)[0].startswith("[browser error] Docker is not running")
    docker.on = True
    assert _run(session) == ["hello"]


def test_failed_start_leaves_no_container(docker, monkeypatch) -> None:
    monkeypatch.setattr(docker_sandbox, "SANDBOX_STARTUP_TIMEOUT", 0)
    docker.status = "created"
    with pytest.raises(SandboxUnavailable, match="could not start"):
        Sandbox().execute("ls")
    assert (docker.started, docker.removed) == (1, 1)


def test_closed_sandbox_does_not_come_back(docker) -> None:
    """A turn still running when its chat is deleted must not start a container."""
    sandbox = Sandbox()
    sandbox.execute("ls")
    sandbox.stop()
    with pytest.raises(SandboxUnavailable, match="closed"):
        sandbox.execute("ls")
    assert docker.started == 1


def test_calls_at_the_same_time_share_one_container(docker) -> None:
    sandbox = Sandbox()
    threads = [threading.Thread(target=sandbox.execute, args=("ls",)) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert docker.started == 1
    assert registry.get_schemas()  # the tools are loaded
