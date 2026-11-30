import hashlib
import json
import secrets
from datetime import datetime, timezone

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException

from app.config import settings


def _fernet() -> Fernet:
    key = settings.mfa_encryption_key
    if not key:
        raise HTTPException(status_code=503, detail="Administrator MFA is not configured")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise HTTPException(status_code=503, detail="Administrator MFA is not configured") from None


def encrypt_secret(secret: str) -> str:
    return _fernet().encrypt(secret.encode("ascii")).decode("ascii")


def decrypt_secret(value: str) -> str:
    try:
        return _fernet().decrypt(value.encode("ascii")).decode("ascii")
    except (InvalidToken, ValueError, UnicodeEncodeError):
        raise HTTPException(status_code=503, detail="Administrator MFA secret cannot be read") from None


def generate_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, email: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name="Support Service")


def verify_totp(secret: str, code: str, last_counter: int | None) -> int | None:
    if len(code) != 6 or not code.isascii() or not code.isdigit():
        return None
    totp = pyotp.TOTP(secret)
    current = totp.timecode(datetime.now(timezone.utc))
    for counter in (current - 1, current, current + 1):
        if counter > (last_counter if last_counter is not None else -1) and secrets.compare_digest(totp.generate_otp(counter), code):
            return counter
    return None


def generate_recovery_codes() -> tuple[list[str], str]:
    codes = [secrets.token_urlsafe(12) for _ in range(10)]
    hashes = [hashlib.sha256(code.encode("ascii")).hexdigest() for code in codes]
    return codes, json.dumps(hashes)


def consume_recovery_code(serialized_hashes: str | None, code: str) -> tuple[str, str] | None:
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
