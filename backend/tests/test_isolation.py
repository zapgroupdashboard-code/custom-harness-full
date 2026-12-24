"""Users must not see each other's conversations."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "harness.db"
    monkeypatch.setattr("backend.harness.config.DB_PATH", str(db_path))
    monkeypatch.setattr("backend.harness.db.engine.DB_PATH", str(db_path))
    # TestClient talks HTTP, so a Secure cookie would be stored and never sent.
    monkeypatch.setattr("backend.auth.COOKIE_SECURE", False)
    # App startup removes leftover sandboxes, which would delete a running app's too.
    monkeypatch.setattr("backend.app.cleanup_orphans", lambda: None)

    from backend.harness.db import engine as engine_mod

    engine_mod.reset_engine()

    from backend.auth import hash_password
    from backend.harness.db.engine import init_db
    from backend.harness.db import repo

    init_db()
    repo.create_user("alice", hash_password("correct-horse-battery"))
    repo.create_user("bob", hash_password("correct-horse-battery"))

    from backend.app import app

    with TestClient(app) as test_client:
        yield test_client

    engine_mod.reset_engine()


def _login(client: TestClient, username: str) -> None:
    response = client.post(
        "/api/auth/login",
        json={"username": username, "password": "correct-horse-battery"},
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 200, response.text


def test_user_cannot_open_another_users_conversation(client: TestClient):
    _login(client, "alice")
    created = client.post(
        "/api/conversations",
        json={},
        headers={"Origin": "http://localhost:5173"},
    )
    assert created.status_code == 200, created.text
    conversation_id = created.json()["id"]

    client.post("/api/auth/logout", headers={"Origin": "http://localhost:5173"})
    _login(client, "bob")

    for method, path in [
        ("get", f"/api/conversations/{conversation_id}"),
        ("patch", f"/api/conversations/{conversation_id}"),
        ("delete", f"/api/conversations/{conversation_id}"),
        ("post", f"/api/conversations/{conversation_id}/end"),
    ]:
        kwargs = {"headers": {"Origin": "http://localhost:5173"}}
        if method == "patch":
            kwargs["json"] = {"title": "stolen"}
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 404, (method, path, response.status_code, response.text)

    listed = client.get("/api/conversations")
    assert listed.status_code == 200
    assert listed.json() == []


def test_health_does_not_require_login(client: TestClient):
    response = client.get("/api/health")
    assert response.status_code == 200
    body = response.json()
    assert "docker" in body
    assert "openrouter_key" in body
