"""Double-submit CSRF tokens and trusted-origin enforcement."""

import secrets

from fastapi import HTTPException, Request

from app.config import settings
from app.security.cookies import CSRF_COOKIE


def csrf_token() -> str:
    """Generate an unpredictable double-submit CSRF token."""
    return secrets.token_urlsafe(32)


def require_csrf(request: Request) -> None:
    """Require a trusted origin and matching cookie/header token on unsafe methods."""
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    if origin and origin not in settings.origin_list:
        raise HTTPException(status_code=403, detail="Untrusted request origin")
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get("x-csrf-token")
    if not cookie or not header or not secrets.compare_digest(cookie, header):
        raise HTTPException(status_code=403, detail="CSRF validation failed")
