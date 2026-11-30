import base64
import os
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main() -> None:
    env_path = Path(".env")
    if env_path.is_symlink() or not env_path.is_file():
        raise SystemExit("Create .env from .env.example before generating keys")

    lines = env_path.read_text(encoding="utf-8").splitlines()
    keys = {"JWT_PRIVATE_KEY_B64", "JWT_PUBLIC_KEY_B64"}
    found: dict[str, int] = {}
    for index, line in enumerate(lines):
        name, separator, value = line.partition("=")
        if separator and name in keys:
            if name in found:
                raise SystemExit("Duplicate JWT key settings in .env")
            found[name] = index
            if value.strip():
                raise SystemExit("JWT keys already exist in .env; move them before generating a replacement")
    if found.keys() != keys:
        raise SystemExit("JWT key settings are missing from .env; copy the current .env.example first")

    key = Ed25519PrivateKey.generate()
    private_der = key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    public_der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    values = {
        "JWT_PRIVATE_KEY_B64": base64.b64encode(private_der).decode("ascii"),
        "JWT_PUBLIC_KEY_B64": base64.b64encode(public_der).decode("ascii"),
    }
    for name, index in found.items():
        lines[index] = f"{name}={values[name]}"

    descriptor, temporary_name = tempfile.mkstemp(prefix=".env.", dir=env_path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            target.write("\n".join(lines) + "\n")
        os.replace(temporary_name, env_path)
        os.chmod(env_path, 0o600)
    finally:
        Path(temporary_name).unlink(missing_ok=True)
    print("Generated JWT signing keys in .env")


if __name__ == "__main__":
    main()
