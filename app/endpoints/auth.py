"""Authentication HTTP parsing, public response projection, and cookie orchestration."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app.config import settings
from app.dependencies import get_auth_service
from app.domain.records import Account
from app.domain.types import UserRole
from app.endpoints.errors import support_errors
from app.schemas.auth import LoginInput, MfaCodeInput, UserCreate, UserOut
from app.security.cookies import (
    CSRF_COOKIE,
    MFA_CHALLENGE_COOKIE,
    SESSION_COOKIE,
    clear_mfa_challenge,
    set_mfa_challenge,
    set_session,
)
from app.security.csrf import csrf_token, require_csrf
from app.security.permissions import current_user
from app.security.tokens import decode_challenge
from app.services.auth import AuthService

router = APIRouter(prefix="/api/auth", tags=["auth"])


def challenge_user(
    request: Request, service: AuthService, *, setup_required: bool
) -> Account:
    """Parse the challenge cookie and resolve its current enrollment state."""
    with support_errors():
        return service.challenge_user(
            decode_challenge(
                request.cookies.get(MFA_CHALLENGE_COOKIE), setup_required=setup_required
            ),
            setup_required=setup_required,
        )


@router.get("/csrf")
def issue_csrf(response: Response):
    """Issue a CSRF token and matching readable cookie."""
    token = csrf_token()
    response.set_cookie(
        CSRF_COOKIE,
        token,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="strict",
        path="/",
        domain=settings.cookie_domain or None,
        max_age=8 * 60 * 60,
    )
    return {"csrf_token": token}


@router.post(
    "/register",
    response_model=UserOut,
    status_code=201,
    dependencies=[Depends(require_csrf)],
)
def register(
    data: UserCreate,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
):
    """Register a customer and establish its session."""
    with support_errors():
        user = service.register(
            str(data.email), data.name, data.password, data.telegram_username
        )
    set_session(response, user)
    return user


@router.post("/login", dependencies=[Depends(require_csrf)])
def login(
    data: LoginInput,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
):
    """Authenticate credentials and return public account data or an MFA challenge."""
    with support_errors():
        user = service.login(str(data.email), data.password)
    if user.role == UserRole.admin:
        set_mfa_challenge(response, user, setup_required=not user.mfa_enabled)
        return {"mfa_required": True, "setup_required": not user.mfa_enabled}
    clear_mfa_challenge(response)
    set_session(response, user)
    return UserOut.model_validate(user)


@router.post("/admin/mfa/setup", dependencies=[Depends(require_csrf)])
def setup_admin_mfa(
    request: Request, service: Annotated[AuthService, Depends(get_auth_service)]
):
    """Begin enrollment for the account identified by the setup challenge."""
    user = challenge_user(request, service, setup_required=True)
    with support_errors():
        return service.setup_mfa(user)


@router.get("/admin/mfa/challenge")
def get_admin_mfa_challenge(
    request: Request, service: Annotated[AuthService, Depends(get_auth_service)]
):
    """Report the current administrator enrollment requirement."""
    try:
        challenge_user(request, service, setup_required=True)
        return {"setup_required": True}
    except HTTPException as error:
        if error.status_code != 401:
            raise
    challenge_user(request, service, setup_required=False)
    return {"setup_required": False}


@router.post("/admin/mfa/verify-setup", dependencies=[Depends(require_csrf)])
def verify_admin_mfa_setup(
    data: MfaCodeInput,
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
):
    """Complete enrollment and issue recovery codes after atomic verification."""
    user = challenge_user(request, service, setup_required=True)
    with support_errors():
        user, codes = service.verify_setup(user, data.code)
    clear_mfa_challenge(response)
    set_session(response, user, mfa_verified=True)
    return {"user": UserOut.model_validate(user), "recovery_codes": codes}


@router.post("/admin/mfa/verify", dependencies=[Depends(require_csrf)])
def verify_admin_mfa(
    data: MfaCodeInput,
    request: Request,
    response: Response,
    service: Annotated[AuthService, Depends(get_auth_service)],
):
    """Consume a TOTP or recovery code before establishing an administrator session."""
    user = challenge_user(request, service, setup_required=False)
    with support_errors():
        user = service.verify_mfa(user, data.code)
    clear_mfa_challenge(response)
    set_session(response, user, mfa_verified=True)
    return UserOut.model_validate(user)


@router.post("/logout", dependencies=[Depends(require_csrf)])
def logout(response: Response):
    """Expire session, CSRF and administrator challenge cookies."""
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        domain=settings.cookie_domain or None,
        secure=settings.cookie_secure,
        httponly=True,
        samesite="strict",
    )
    response.delete_cookie(
        CSRF_COOKIE,
        path="/",
        domain=settings.cookie_domain or None,
        secure=settings.cookie_secure,
        samesite="strict",
    )
    clear_mfa_challenge(response)
    return {"ok": True}


@router.get("/me", response_model=UserOut)
def me(user: Annotated[Account, Depends(current_user)]):
    """Return the authenticated public account projection."""
    return user
