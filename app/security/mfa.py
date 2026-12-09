"""TOTP, encrypted enrollment secrets and recovery-code cryptography."""

import hashlib
import json
import secrets
from datetime import datetime, timezone

import pyotp
from cryptography.fernet import Fernet, InvalidToken

from app.config import settings
from app.domain.errors import Unavailable


def _fernet() -> Fernet:
    key = settings.mfa_encryption_key
    if not key:
        raise Unavailable("Administrator MFA is not configured")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise Unavailable("Administrator MFA is not configured") from None


def encrypt_secret(secret: str) -> str:
    """Encrypt an enrollment secret with the configured MFA key."""
    return _fernet().encrypt(secret.encode("ascii")).decode("ascii")


def decrypt_secret(value: str) -> str:
    """Decrypt an enrollment secret or report an unavailable MFA configuration."""
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError, UnicodeEncodeError):
        raise Unavailable("Administrator MFA secret cannot be read") from None


def generate_secret() -> str:
    """Create a random base32 secret suitable for TOTP enrollment."""
    return pyotp.random_base32()


def provisioning_uri(secret: str, email: str) -> str:
    """Create an authenticator enrollment URI for this account."""
    return pyotp.TOTP(secret).provisioning_uri(
        name=email, issuer_name="Support Service"
    )


def verify_totp(secret: str, code: str, last_counter: int | None) -> int | None:
    """Accept a code within one time step only if its counter is newer."""
    if len(code) != 6 or not code.isascii() or not code.isdigit():
        return None
    totp = pyotp.TOTP(secret)
    current = totp.timecode(datetime.now(timezone.utc))
    for counter in (current - 1, current, current + 1):
        if counter > (
            last_counter if last_counter is not None else -1
        ) and secrets.compare_digest(totp.generate_otp(counter), code):
            return counter
    return None


def generate_recovery_codes() -> tuple[list[str], str]:
    """Return plaintext one-time codes and their serialized SHA-256 hashes."""
    codes = [secrets.token_urlsafe(12) for _ in range(10)]
    hashes = [hashlib.sha256(code.encode("ascii")).hexdigest() for code in codes]
    return codes, json.dumps(hashes)


def consume_recovery_code(
    serialized_hashes: str | None, code: str
) -> tuple[str, str] | None:
    """Remove one matching hash and retain the original string for compare-and-set."""
    if not serialized_hashes or len(code) > 32:
        return None
    try:
        hashes: list[str] = json.loads(serialized_hashes)
    except (TypeError, json.JSONDecodeError):
        return None
    candidate = hashlib.sha256(code.encode("utf-8")).hexdigest()
    for index, stored in enumerate(hashes):
        if isinstance(stored, str) and secrets.compare_digest(candidate, stored):
            hashes.pop(index)
            return serialized_hashes, json.dumps(hashes)
    return None
