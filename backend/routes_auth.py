"""Login, logout, current user, and password change."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from backend.auth import (
    authenticate_user,
    check_rate_limit,
    clear_login_failures,
    client_ip,
    create_login_session,
    get_current_user,
    hash_password,
    logout_current,
    record_login_failure,
    verify_password,
)
from backend.schemas import ChangePasswordRequest, LoginRequest, UserOut
from backend.harness.db import repo
from backend.harness.db.models import User


router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=UserOut)
def login(payload: LoginRequest, request: Request, response: Response) -> UserOut:
    ip = client_ip(request)
    check_rate_limit(payload.username, ip)
    user = authenticate_user(payload.username, payload.password)
    if user is None:
        record_login_failure(payload.username, ip)
        raise HTTPException(status_code=401, detail="Invalid username or password")
    clear_login_failures(payload.username, ip)
    create_login_session(user, request, response)
    return UserOut(username=user.username)


@router.post("/logout")
def logout(request: Request, response: Response) -> dict:
    logout_current(request, response)
    return {"ok": True}


@router.post("/logout-all")
def logout_all(
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
) -> dict:
    repo.delete_user_sessions(user.id)
    logout_current(request, response)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut(username=user.username)


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> dict:
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid username or password")
    new_hash = hash_password(payload.new_password)
    repo.update_password(user.id, new_hash)
    token = request.cookies.get("harness_session")
    current_hash = None
    if token:
        from backend.auth import hash_token

        current_hash = hash_token(token)
    repo.delete_user_sessions(user.id, except_hash=current_hash)
    return {"ok": True}
