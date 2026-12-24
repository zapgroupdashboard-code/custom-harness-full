"""The model list, and which models can be saved in settings."""

from __future__ import annotations

from backend.harness.config import MODEL
from backend.harness.db import repo
from backend.harness.models import MODELS
from backend.tests.test_isolation import client  # noqa: F401  (fixture)


def sign_in(client) -> None:  # noqa: F811
    response = client.post(
        "/api/auth/login", json={"username": "alice", "password": "correct-horse-battery"}
    )
    assert response.status_code == 200


def test_default_model_is_listed() -> None:
    assert MODEL in MODELS


def test_models_need_sign_in(client) -> None:  # noqa: F811
    assert client.get("/api/models").status_code == 401


def test_pick_a_listed_model_only(client) -> None:  # noqa: F811
    sign_in(client)
    ids = [model["id"] for model in client.get("/api/models").json()]
    assert ids == list(MODELS)

    saved = client.put("/api/settings", json={"model": ids[-1], "step_budget": 25})
    assert saved.status_code == 200
    assert client.get("/api/settings").json()["model"] == ids[-1]

    refused = client.put("/api/settings", json={"model": "made/up", "step_budget": 25})
    assert refused.status_code == 400
    assert client.get("/api/settings").json()["model"] == ids[-1]


def test_saved_model_that_left_the_list_still_saves(client) -> None:  # noqa: F811
    sign_in(client)
    user = repo.get_user_by_username("alice")
    repo.put_settings(user.id, "old/model", 25)
    response = client.put("/api/settings", json={"model": "old/model", "step_budget": 30})
    assert response.status_code == 200
