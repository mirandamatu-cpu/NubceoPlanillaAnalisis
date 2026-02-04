from __future__ import annotations

import os
import secrets
from typing import Set

from fastapi import Header, HTTPException


_TOKENS: Set[str] = set()


def verify_credentials(username: str, password: str) -> bool:
    expected_user = os.getenv("ADMIN_USER", "")
    expected_pass = os.getenv("ADMIN_PASS", "")
    if not expected_user or not expected_pass:
        return False
    return username == expected_user and password == expected_pass


def issue_token(username: str) -> str:
    token = secrets.token_urlsafe(32)
    _TOKENS.add(token)
    return token


def revoke_token(token: str) -> None:
    _TOKENS.discard(token)


def require_auth(authorization: str | None = Header(None)) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="No autorizado")
    token = authorization.split(" ", 1)[1].strip()
    if token not in _TOKENS:
        raise HTTPException(status_code=401, detail="Token inválido")
    return token
