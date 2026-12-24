"""The user's MCP servers: list, add, turn on or off, remove."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from backend.auth import get_current_user
from backend.harness import mcp_client
from backend.harness.db import repo
from backend.harness.db.models import User
from backend.schemas import McpServerCreate, McpServerOut, McpServerUpdate


router = APIRouter(prefix="/api/mcp", tags=["mcp"])


def _out(server: mcp_client.McpServer) -> McpServerOut:
    return McpServerOut(
        id=server.id,
        name=server.name,
        kind=server.kind,
        target=server.target,
        secret_names=list(server.secrets),  # names only, the values stay here
        enabled=server.enabled,
        **mcp_client.state(server),
    )


@router.get("", response_model=list[McpServerOut])
def list_servers(user: User = Depends(get_current_user)) -> list[McpServerOut]:
    return [_out(server) for server in repo.list_mcp_servers(user.id)]


@router.post("", response_model=McpServerOut)
def add_server(
    payload: McpServerCreate, user: User = Depends(get_current_user)
) -> McpServerOut:
    problem = mcp_client.check_server(
        payload.name, payload.kind, payload.target, payload.secrets
    )
    if problem:
        raise HTTPException(status_code=400, detail=problem)
    server = repo.add_mcp_server(
        user.id, payload.name, payload.kind, payload.target, payload.secrets
    )
    if server is None:
        raise HTTPException(status_code=409, detail="You already have a server with this name")
    mcp_client.connect(server)
    return _out(server)


@router.patch("/{server_id}", response_model=McpServerOut)
def update_server(
    server_id: int, payload: McpServerUpdate, user: User = Depends(get_current_user)
) -> McpServerOut:
    server = repo.set_mcp_server_enabled(server_id, user.id, payload.enabled)
    if server is None:
        raise HTTPException(status_code=404, detail="Server not found")
    if server.enabled:
        mcp_client.connect(server)  # also retries one that failed
    else:
        mcp_client.disconnect(server.id)
    return _out(server)


@router.delete("/{server_id}")
def remove_server(server_id: int, user: User = Depends(get_current_user)) -> dict:
    if not repo.delete_mcp_server(server_id, user.id):
        raise HTTPException(status_code=404, detail="Server not found")
    mcp_client.disconnect(server_id)
    return {"ok": True}
