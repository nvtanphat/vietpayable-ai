"""PBKDF2 password hashing and HMAC-signed session tokens with role guards."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from typing import Any

from fastapi import Depends, Header, HTTPException

from domain.config import RuntimeSettings


def hash_password(password: str, salt: str | None = None) -> str:
    actual_salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), actual_salt.encode("utf-8"), 120_000)
    return f"{actual_salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if "$" not in stored_hash:
        return False
    salt, expected = stored_hash.split("$", 1)
    candidate = hash_password(password, salt=salt).split("$", 1)[1]
    return hmac.compare_digest(candidate, expected)


def create_access_token(username: str, role: str, settings: RuntimeSettings) -> str:
    secret = settings.require_auth_secret().encode("utf-8")
    payload = {
        "sub": username,
        "role": role,
        "exp": int(time.time()) + settings.auth_token_ttl_seconds,
    }
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("ascii").rstrip("=")
    sig = hmac.new(secret, body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{body}.{sig}"


def decode_access_token(token: str, settings: RuntimeSettings) -> dict[str, Any]:
    secret = settings.require_auth_secret().encode("utf-8")
    if "." not in token:
        raise HTTPException(status_code=401, detail="Malformed bearer token")
    body, sig = token.split(".", 1)
    expected = hmac.new(secret, body.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        raise HTTPException(status_code=401, detail="Invalid bearer token signature")
    pad = "=" * (-len(body) % 4)
    payload = json.loads(base64.urlsafe_b64decode((body + pad).encode("ascii")).decode("utf-8"))
    if int(payload.get("exp", 0)) < int(time.time()):
        raise HTTPException(status_code=401, detail="Bearer token expired")
    return dict(payload)


def get_settings() -> RuntimeSettings:
    return RuntimeSettings()


def require_user(
    authorization: str | None = Header(default=None),
    settings: RuntimeSettings = Depends(get_settings),
) -> dict[str, Any]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Authentication required")
    return decode_access_token(authorization.split(" ", 1)[1].strip(), settings)


def require_approver(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if user.get("role") != "approver":
        raise HTTPException(status_code=403, detail="Approver role required")
    return user
