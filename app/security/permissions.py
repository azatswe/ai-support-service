"""HTTP authentication and role/permission dependencies; no persistence queries."""

from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.dependencies import get_auth_service
from app.domain.errors import SupportError
from app.domain.records import Account
from app.domain.types import UserRole
from app.security.cookies import SESSION_COOKIE
from app.security.tokens import decode_session
from app.services.auth import AuthService

bearer = HTTPBearer(auto_error=False)


def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Account:
    """Resolve the signed identity and its current account permissions."""
    token = request.cookies.get(SESSION_COOKIE) or (
        credentials.credentials if credentials else None
    )
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required"
        )
    try:
        return service.authenticated(*decode_session(token))
    except SupportError as error:
        raise HTTPException(status_code=401, detail=str(error)) from None


def admin_only(user: Annotated[Account, Depends(current_user)]) -> Account:
    """Require the current account role to be administrator."""
    if user.role != UserRole.admin:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


def manager_permission(
    permission: Literal["can_manage_tickets", "can_manage_help_center"],
):
    """Create a dependency accepting administrators or a permitted manager."""

    def check_permission(user: Annotated[Account, Depends(current_user)]) -> Account:
        if user.role == UserRole.admin:
            return user
        if user.role != UserRole.manager or not getattr(user, permission):
            raise HTTPException(
                status_code=403, detail="This manager permission is required"
            )
        return user

    return check_permission
