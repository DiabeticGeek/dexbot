"""Server-side JWT authentication for trading control endpoints.

Replaces the hardcoded client-side password from the screener's App.tsx.
All order/kill-switch endpoints require a valid JWT token.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from ..config import get_settings

_security = HTTPBearer()


def create_token(password: str) -> Optional[str]:
    s = get_settings()
    if password != s.admin_password:
        return None
    expire = datetime.now(timezone.utc) + timedelta(minutes=s.jwt_expire_minutes)
    payload = {"sub": "admin", "exp": expire}
    return jwt.encode(payload, s.jwt_secret, algorithm=s.jwt_algorithm)


def verify_token(
    credentials: HTTPAuthorizationCredentials = Depends(_security),
) -> bool:
    s = get_settings()
    try:
        payload = jwt.decode(
            credentials.credentials, s.jwt_secret, algorithms=[s.jwt_algorithm]
        )
        return payload.get("sub") == "admin"
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
