import base64
import os
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)


def load_pair(private_bytes: bytes, public_bytes: bytes) -> tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    private_der = base64.b64decode(private_bytes, validate=True)
    public_der = base64.b64decode(public_bytes, validate=True)
    private_key = serialization.load_der_private_key(private_der, password=None)
    public_key = serialization.load_der_public_key(public_der)
    if not isinstance(private_key, Ed25519PrivateKey) or not isinstance(public_key, Ed25519PublicKey):
        raise ValueError("JWT keys must be Ed25519")
    private_raw = private_key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    public_raw = public_key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    if private_raw != public_raw:
        raise ValueError("JWT key files do not match")
    return private_key, public_key


def update_env(env_path: Path, private_b64: bytes | None, public_b64: bytes | None) -> None:
    if env_path.is_symlink() or not env_path.is_file():
        raise SystemExit("Create .env from .env.example before generating keys")
    lines = env_path.read_text(encoding="utf-8").splitlines()
    key_names = {"JWT_PRIVATE_KEY_B64", "JWT_PUBLIC_KEY_B64"}
    indexes: dict[str, int] = {}
    values: dict[str, str] = {}
    for index, line in enumerate(lines):
        name, separator, value = line.partition("=")
        if separator and name in key_names:
            if name in indexes:
                raise SystemExit("Duplicate JWT key settings in .env")
            indexes[name] = index
            values[name] = value.strip()
    old_private = values.get("JWT_PRIVATE_KEY_B64", "")
    old_public = values.get("JWT_PUBLIC_KEY_B64", "")
    if bool(old_private) != bool(old_public):
        raise SystemExit("Both JWT key settings must be present together")
    if old_private:
        if private_b64 is not None and (old_private.encode() != private_b64 or old_public.encode() != public_b64):
            raise SystemExit("JWT keys in .env do not match the files in secrets/")
        try:
            load_pair(old_private.encode(), old_public.encode())
        except (ValueError, TypeError):
            raise SystemExit("JWT keys in .env are invalid") from None
        for name, index in indexes.items():
            lines[index] = f"{name}="
    else:
        os.chmod(env_path, 0o600)
        return

    descriptor, temporary_name = tempfile.mkstemp(prefix=".env.", dir=env_path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            target.write("\n".join(lines) + "\n")
        os.replace(temporary_name, env_path)
        os.chmod(env_path, 0o600)
    finally:
        Path(temporary_name).unlink(missing_ok=True)


def write_secret(path: Path, content: bytes) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    try:
        os.fchmod(descriptor, 0o444)
        with os.fdopen(descriptor, "wb") as target:
            target.write(content)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def main() -> None:
    env_path = Path(".env")
    secrets_dir = Path("secrets")
    if secrets_dir.is_symlink():
        raise SystemExit("secrets/ must not be a symbolic link")
    secrets_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(secrets_dir, 0o700)
    private_path = secrets_dir / "jwt_private_key.b64"
    public_path = secrets_dir / "jwt_public_key.b64"

    if private_path.is_symlink() or public_path.is_symlink():
        raise SystemExit("JWT key files must not be symbolic links")
    private_exists = private_path.is_file()
    public_exists = public_path.is_file()
    if private_exists != public_exists:
        raise SystemExit("Both JWT key files must exist together")
    if private_exists:
        try:
            load_pair(private_path.read_bytes(), public_path.read_bytes())
        except (OSError, TypeError, ValueError):
            raise SystemExit("JWT key files in secrets/ are invalid") from None
        update_env(env_path, private_path.read_bytes().strip(), public_path.read_bytes().strip())
        print("JWT key files already exist")
        return

    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.is_file() and not env_path.is_symlink() else None
    if lines is None:
        raise SystemExit("Create .env from .env.example before generating keys")
    legacy_values: dict[str, str] = {}
    for line in lines:
        name, separator, value = line.partition("=")
        if separator and name in {"JWT_PRIVATE_KEY_B64", "JWT_PUBLIC_KEY_B64"}:
            if name in legacy_values:
                raise SystemExit("Duplicate JWT key settings in .env")
            legacy_values[name] = value.strip()
    if bool(legacy_values.get("JWT_PRIVATE_KEY_B64")) != bool(legacy_values.get("JWT_PUBLIC_KEY_B64")):
        raise SystemExit("Both JWT key settings must be present together")

    if legacy_values.get("JWT_PRIVATE_KEY_B64"):
        private_b64 = legacy_values["JWT_PRIVATE_KEY_B64"].encode()
        public_b64 = legacy_values["JWT_PUBLIC_KEY_B64"].encode()
        try:
            load_pair(private_b64, public_b64)
        except (ValueError, TypeError):
            raise SystemExit("JWT keys in .env are invalid") from None
    else:
        key = Ed25519PrivateKey.generate()
        private_der = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        public_der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        private_b64 = base64.b64encode(private_der)
        public_b64 = base64.b64encode(public_der)

    private_created = False
    try:
        write_secret(private_path, private_b64)
        private_created = True
        write_secret(public_path, public_b64)
    except FileExistsError:
        if private_created:
            private_path.unlink(missing_ok=True)
        raise SystemExit("JWT key files already exist; inspect secrets/ before retrying") from None
    except BaseException:
        if private_created:
            private_path.unlink(missing_ok=True)
        raise

    update_env(env_path, private_b64, public_b64)
    print("Generated JWT signing key files in secrets/")


if __name__ == "__main__":
    main()
