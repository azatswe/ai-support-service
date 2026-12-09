"""Signed JWT creation and validation using the configured Ed25519 key pair."""

import base64
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)

from app.config import settings
from app.domain.errors import Unauthorized
from app.domain.records import Account

JWT_ALGORITHM = "EdDSA"
JWT_ISSUER = "ai-support-service"
JWT_AUDIENCE = "support-api"


def load_signing_keys() -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    """Load and validate the configured matching Ed25519 key pair."""
    try:
        private_der = base64.b64decode(
            settings.jwt_private_key_path.read_bytes(), validate=True
        )
        public_der = base64.b64decode(
            settings.jwt_public_key_path.read_bytes(), validate=True
        )
        private_key = serialization.load_der_private_key(private_der, password=None)
        public_key = serialization.load_der_public_key(public_der)
        if not isinstance(private_key, Ed25519PrivateKey) or not isinstance(
            public_key, Ed25519PublicKey
        ):
            raise ValueError
        private_public = private_key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        configured_public = public_key.public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )
        if private_public != configured_public:
            raise ValueError
        return private_key, public_key
    except (OSError, TypeError, ValueError, UnsupportedAlgorithm):
        raise RuntimeError("JWT signing key configuration is invalid") from None


JWT_PRIVATE_KEY, JWT_PUBLIC_KEY = load_signing_keys()


def create_session(user: Account, *, mfa_verified: bool = False) -> str:
    """Sign an eight-hour account session with explicit MFA verification state."""
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user.id),
            "iat": now,
            "exp": now + timedelta(hours=8),
            "iss": JWT_ISSUER,
            "aud": JWT_AUDIENCE,
            "mfa": mfa_verified,
        },
        JWT_PRIVATE_KEY,
        algorithm=JWT_ALGORITHM,
    )


def create_mfa_challenge(user: Account, *, setup_required: bool) -> str:
    """Sign a five-minute administrator challenge bound to enrollment state."""
    now = datetime.now(timezone.utc)
    return jwt.encode(
        {
            "sub": str(user.id),
            "purpose": "admin_mfa",
            "setup": setup_required,
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "iss": JWT_ISSUER,
            "aud": JWT_AUDIENCE,
        },
        JWT_PRIVATE_KEY,
        algorithm=JWT_ALGORITHM,
    )


def decode_session(token: str) -> tuple[uuid.UUID, bool]:
    """Validate signature, required claims and subject before account lookup."""
    try:
        payload = jwt.decode(
            token,
            JWT_PUBLIC_KEY,
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={"require": ["sub", "iat", "exp", "iss", "aud"]},
        )
        return uuid.UUID(payload["sub"]), payload.get("mfa") is True
    except (jwt.PyJWTError, KeyError, ValueError):
        raise Unauthorized("Invalid or expired session") from None


def decode_challenge(token: str | None, *, setup_required: bool) -> uuid.UUID:
    """Require the challenge purpose and expected enrollment state."""
    if not token:
        raise Unauthorized("Administrator verification required")
    try:
        payload = jwt.decode(
            token,
            JWT_PUBLIC_KEY,
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            audience=JWT_AUDIENCE,
            options={"require": ["sub", "iat", "exp", "iss", "aud"]},
        )
        if (
            payload.get("purpose") != "admin_mfa"
            or payload.get("setup") is not setup_required
        ):
            raise ValueError
        return uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise Unauthorized("Administrator verification expired") from None
