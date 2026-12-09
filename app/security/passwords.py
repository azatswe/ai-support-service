"""Password hashing adapter shared by HTTP authentication and CLI provisioning."""

from pwdlib import PasswordHash

password_hash = PasswordHash.recommended()


def hash_password(password: str) -> str:
    """Hash a password with the recommended password-hashing policy."""
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    """Verify a password and treat malformed stored hashes as a mismatch."""
    try:
        return password_hash.verify(password, hashed)
    except (ValueError, TypeError):
        return False


class PasswordAdapter:
    """Implement the application password port using the configured password hasher."""

    hash = staticmethod(hash_password)
    verify = staticmethod(verify_password)
