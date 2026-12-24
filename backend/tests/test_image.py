"""The generate_image tool, its setting, and showing images."""

from __future__ import annotations

import base64
import sqlite3
from types import SimpleNamespace as Obj

import pytest

from backend import routes_chat, runtime
from backend.harness.config import IMAGE_MODEL
from backend.harness.core.session import AgentSession
from backend.harness.db import engine, repo
from backend.harness.models import IMAGE_MODELS
from backend.harness.tools import filesystem, image, registry
from backend.tests.test_isolation import _login, client  # noqa: F401  (fixture)

PNG = b"\x89PNG fake"


@pytest.fixture()
def api(tmp_path, monkeypatch):
    """A fake image API. Set `reply` to change what it returns."""
    workspace = (tmp_path / "ws").resolve()
    workspace.mkdir()
    monkeypatch.setattr(filesystem, "WORKSPACE", workspace)
    monkeypatch.setattr(routes_chat, "WORKSPACE", workspace)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test")
    fake = Obj(calls=[], workspace=workspace)
    fake.reply = Obj(
        data=[Obj(b64_json=base64.b64encode(PNG).decode(), media_type="image/png")],
        usage=Obj(cost=0.034),
    )

    def generate(**kwargs):
        fake.calls.append(kwargs)
        if isinstance(fake.reply, Exception):
            raise fake.reply
        return fake.reply

    monkeypatch.setattr(image, "OpenRouter", lambda **_: Obj(images=Obj(generate=generate)))
    return fake


def test_default_model_is_listed() -> None:
    assert IMAGE_MODEL in IMAGE_MODELS


def test_saves_the_image_and_never_overwrites(api) -> None:
    args = {"prompt": "a red panda", "filename": "red panda"}
    assert registry.dispatch("generate_image", args, log=False) == (
        f"Created images/red-panda.png ({IMAGE_MODEL}, $0.034)"
    )
    assert "images/red-panda-2.png" in registry.dispatch("generate_image", args, log=False)
    assert (api.workspace / "images/red-panda.png").read_bytes() == PNG
    assert api.calls[0]["input_references"] is None


@pytest.mark.parametrize("name", ["../../evil", "..\\..\\evil", "C:\\x\\evil.exe", "/etc/evil"])
def test_file_stays_in_the_images_folder(api, name) -> None:
    assert "Created images/evil.png" in image.generate_image("x", filename=name)
    assert [p.name for p in api.workspace.rglob("*.png")] == ["evil.png"]


def test_edits_a_workspace_image(api) -> None:
    (api.workspace / "cat.png").write_bytes(PNG)
    assert image.generate_image("make it blue", input_images=["cat.png"]).startswith("Created ")
    url = api.calls[0]["input_references"][0]["image_url"]["url"]
    assert url == "data:image/png;base64," + base64.b64encode(PNG).decode()


@pytest.mark.parametrize("path", ["../secret.png", "notes.txt", "missing.png"])
def test_bad_input_images_are_refused_before_paying(api, path) -> None:
    (api.workspace / "notes.txt").write_text("x")
    (api.workspace.parent / "secret.png").write_bytes(PNG)
    assert "error" in image.generate_image("x", input_images=[path])
    assert api.calls == []


def test_failures_are_reported(api) -> None:
    good = api.reply
    api.reply = RuntimeError("no credits")
    assert "no credits" in image.generate_image("x")
    api.reply = Obj(data=[], usage=None)
    assert "no image" in image.generate_image("x")
    good.data[0].media_type = "image/svg+xml"
    api.reply = good
    assert "unsupported type" in image.generate_image("x")
    assert not list(api.workspace.rglob("*.*"))


def test_agent_uses_the_model_from_settings(client, api, monkeypatch) -> None:  # noqa: F811
    for name in ("_sessions", "_locks", "_last_used", "_owners", "_last_presence"):
        monkeypatch.setattr(runtime, name, {})
    monkeypatch.setattr(AgentSession, "ensure_sandbox", lambda self: None)
    call = Obj(id="1", type="function", function=Obj(name="generate_image", arguments='{"prompt": "x"}'))
    replies = [Obj(content="", tool_calls=[call], role="assistant"), Obj(content="done", tool_calls=None)]
    model = Obj(send=lambda **_: Obj(choices=[Obj(message=replies.pop(0))], usage=None))
    monkeypatch.setattr(runtime, "_client", Obj(chat=model))
    _login(client, "alice")
    picked = list(IMAGE_MODELS)[-1]
    chat_model = client.get("/api/settings").json()["model"]
    client.put(
        "/api/settings", json={"model": chat_model, "image_model": picked, "step_budget": 5}
    )
    chat = client.post("/api/conversations", json={}).json()["id"]
    client.post(f"/api/conversations/{chat}/messages", json={"content": "draw x"})
    assert [c["model"] for c in api.calls] == [picked]
    runs = client.get(f"/api/conversations/{chat}").json()["tool_runs"]
    assert runs[0]["result"].startswith("Created images/image.png")


def test_image_model_setting(client) -> None:  # noqa: F811
    assert client.get("/api/image-models").status_code == 401
    _login(client, "alice")
    ids = [m["id"] for m in client.get("/api/image-models").json()]
    assert ids == list(IMAGE_MODELS)
    settings = client.get("/api/settings").json()
    assert settings["image_model"] == IMAGE_MODEL

    base = {"model": settings["model"], "step_budget": 25}
    assert client.put("/api/settings", json={**base, "image_model": ids[-1]}).status_code == 200
    # Leaving it out keeps the saved one; unknown and chat models are refused.
    assert client.put("/api/settings", json=base).json()["image_model"] == ids[-1]
    for bad in ("made/up", settings["model"]):
        assert client.put("/api/settings", json={**base, "image_model": bad}).status_code == 400
    assert client.get("/api/settings").json()["image_model"] == ids[-1]


def test_show_image(client, api) -> None:  # noqa: F811
    (api.workspace / "a.png").write_bytes(PNG)
    (api.workspace / "page.html").write_text("<script>1</script>")
    (api.workspace / "v.svg").write_text("<svg/>")
    url = "/api/workspace/image?path="
    assert client.get(url + "a.png").status_code == 401
    _login(client, "alice")
    shown = client.get(url + "a.png")
    assert shown.content == PNG and shown.headers["content-type"] == "image/png"
    assert client.get(url + "page.html").status_code == 415
    assert client.get(url + "v.svg").status_code == 415
    assert client.get(url + "../secret.png").status_code == 400


def test_old_database_gets_the_new_column(tmp_path, monkeypatch) -> None:
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.execute(
            "CREATE TABLE user_settings (user_id INTEGER PRIMARY KEY, model VARCHAR NOT NULL,"
            " step_budget INTEGER NOT NULL)"
        )
        db.execute("INSERT INTO user_settings VALUES (1, 'my/model', 40)")
    db.close()
    monkeypatch.setattr(engine, "DB_PATH", str(path))
    engine.reset_engine()
    try:
        engine.init_db()
        engine.init_db()  # a second start must not fail
        assert repo.get_settings(1) == {
            "model": "my/model",
            "image_model": IMAGE_MODEL,
            "step_budget": 40,
        }
    finally:
        engine.reset_engine()
