"""Session, challenge and CSRF cookie settings shared by authentication endpoints."""

from fastapi import Response

from app.config import settings
from app.domain.records import Account
from app.security.tokens import create_mfa_challenge, create_session

SESSION_COOKIE = "support_session"
CSRF_COOKIE = "support_csrf"
MFA_CHALLENGE_COOKIE = "admin_mfa_challenge"


def set_session(
    response: Response, user: Account, *, mfa_verified: bool = False
) -> None:
    """Set the established secure session-cookie attributes."""
    response.set_cookie(
        SESSION_COOKIE,
        create_session(user, mfa_verified=mfa_verified),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
        domain=settings.cookie_domain or None,
        max_age=8 * 60 * 60,
    )


def set_mfa_challenge(
    response: Response, user: Account, *, setup_required: bool
) -> None:
    """Clear a full session and set a path-scoped verification challenge."""
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        domain=settings.cookie_domain or None,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )
    response.set_cookie(
        MFA_CHALLENGE_COOKIE,
        create_mfa_challenge(user, setup_required=setup_required),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/api/auth/admin/mfa",
        domain=settings.cookie_domain or None,
        max_age=5 * 60,
    )


def clear_mfa_challenge(response: Response) -> None:
    """Expire the challenge cookie using its original scope and attributes."""
    response.delete_cookie(
        MFA_CHALLENGE_COOKIE,
        path="/api/auth/admin/mfa",
        domain=settings.cookie_domain or None,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )
