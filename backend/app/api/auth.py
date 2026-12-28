"""Lightweight private passphrase auth gate using HMAC-SHA256 signed HttpOnly cookies."""

from __future__ import annotations

import hashlib
import hmac
import time

from fastapi import APIRouter, HTTPException, Request, Response, status
from pydantic import BaseModel

from app.config import get_settings

COOKIE_NAME = "lml_session"
SESSION_TTL_SEC = 60 * 60 * 24 * 14  # 14 days

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    password: str


def _sign_token(expiry: int, secret: str) -> str:
    payload = f"auth:{expiry}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{expiry}.{sig}"


def verify_session_token(token: str | None, secret: str) -> bool:
    if not token or "." not in token:
        return False
    exp_str, sig = token.split(".", 1)
    try:
        expiry = int(exp_str)
    except ValueError:
        return False
    if expiry < int(time.time()):
        return False
    expected = _sign_token(expiry, secret).split(".", 1)[1]
    return hmac.compare_digest(sig, expected)


def require_auth(request: Request) -> None:
    settings = get_settings()
    if settings.disable_auth:
        return
    token = request.cookies.get(COOKIE_NAME)
    if not verify_session_token(token, settings.auth_secret):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )


@router.post("/login")
def login(body: LoginRequest, response: Response) -> dict[str, bool]:
    settings = get_settings()
    if not hmac.compare_digest(body.password, settings.auth_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid passphrase",
        )
    expiry = int(time.time()) + SESSION_TTL_SEC
    token = _sign_token(expiry, settings.auth_secret)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_SEC,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
    return {"authenticated": True}


@router.post("/logout")
def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(key=COOKIE_NAME, path="/")
    return {"authenticated": False}


@router.get("/me")
def me(request: Request) -> dict[str, bool]:
    settings = get_settings()
    if settings.disable_auth:
        return {"authenticated": True}
    token = request.cookies.get(COOKIE_NAME)
    return {"authenticated": verify_session_token(token, settings.auth_secret)}
