import base64
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.exceptions import UnsupportedAlgorithm
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User, UserRole

password_hash = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)
JWT_ALGORITHM = "EdDSA"
JWT_ISSUER = "ai-support-service"
JWT_AUDIENCE = "support-api"
SESSION_COOKIE = "support_session"
CSRF_COOKIE = "support_csrf"


def load_signing_keys() -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    try:
        private_der = base64.b64decode(settings.jwt_private_key_path.read_bytes(), validate=True)
        public_der = base64.b64decode(settings.jwt_public_key_path.read_bytes(), validate=True)
        private_key = serialization.load_der_private_key(private_der, password=None)
        public_key = serialization.load_der_public_key(public_der)
        if not isinstance(private_key, Ed25519PrivateKey) or not isinstance(public_key, Ed25519PublicKey):
            raise ValueError
        private_public = private_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        configured_public = public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
        if private_public != configured_public:
            raise ValueError
        return private_key, public_key
    except (OSError, TypeError, ValueError, UnsupportedAlgorithm):
        raise RuntimeError("JWT signing key configuration is invalid") from None


JWT_PRIVATE_KEY, JWT_PUBLIC_KEY = load_signing_keys()


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return password_hash.verify(password, hashed)
    except (ValueError, TypeError):
        return False


def csrf_token() -> str:
    return secrets.token_urlsafe(32)


def create_session(user: User, *, mfa_verified: bool = False) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user.id), "iat": now, "exp": now + timedelta(hours=8), "iss": JWT_ISSUER, "aud": JWT_AUDIENCE, "mfa": mfa_verified}, JWT_PRIVATE_KEY, algorithm=JWT_ALGORITHM)


def create_mfa_challenge(user: User, *, setup_required: bool) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": str(user.id), "purpose": "admin_mfa", "setup": setup_required, "iat": now, "exp": now + timedelta(minutes=5), "iss": JWT_ISSUER, "aud": JWT_AUDIENCE}, JWT_PRIVATE_KEY, algorithm=JWT_ALGORITHM)


def current_user(request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)], db: Annotated[Session, Depends(get_db)]) -> User:
    token = request.cookies.get(SESSION_COOKIE) or (credentials.credentials if credentials else None)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required")
    try:
        payload = jwt.decode(token, JWT_PUBLIC_KEY, algorithms=[JWT_ALGORITHM], issuer=JWT_ISSUER, audience=JWT_AUDIENCE, options={"require": ["sub", "iat", "exp", "iss", "aud"]})
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired session") from None
    user = db.get(User, user_id)
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Account unavailable")
    if user.role == UserRole.admin and payload.get("mfa") is not True:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Administrator MFA required")
    return user


def require_csrf(request: Request) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    origin = request.headers.get("origin")
    if origin and origin not in settings.origin_list:
        raise HTTPException(status_code=403, detail="Untrusted request origin")
    cookie = request.cookies.get(CSRF_COOKIE)
    header = request.headers.get("x-csrf-token")
    if not cookie or not header or not secrets.compare_digest(cookie, header):
        raise HTTPException(status_code=403, detail="CSRF validation failed")


def admin_only(user: Annotated[User, Depends(current_user)]) -> User:
    if user.role != UserRole.admin:
        raise HTTPException(status_code=403, detail="Administrator access required")
    return user


def manager_permission(permission: Literal["can_manage_tickets", "can_manage_help_center"]):
    def check_permission(user: Annotated[User, Depends(current_user)]) -> User:
        if user.role == UserRole.admin:
            return user
        if user.role != UserRole.manager or not getattr(user, permission):
            raise HTTPException(status_code=403, detail="This manager permission is required")
        return user

    return check_permission
