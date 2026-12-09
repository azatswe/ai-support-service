import base64
import os
import subprocess
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy.exc import OperationalError

from app.generate_jwt_keys import load_pair
from app.db.session import engine
from app.wait_for_database import wait_for_database

ROOT = Path(__file__).resolve().parents[1]
KEYGEN = ROOT / "app" / "generate_jwt_keys.py"


def run_keygen(directory: Path) -> None:
    subprocess.run([sys.executable, str(KEYGEN)], cwd=directory, check=True, capture_output=True, text=True)


def test_key_generation_writes_reusable_file_sources(tmp_path):
    (tmp_path / ".env").write_text("POSTGRES_PASSWORD=local-test\n", encoding="utf-8")

    run_keygen(tmp_path)
    private_path = tmp_path / "secrets" / "jwt_private_key.b64"
    public_path = tmp_path / "secrets" / "jwt_public_key.b64"
    first_private = private_path.read_bytes()
    first_public = public_path.read_bytes()

    load_pair(first_private, first_public)
    assert os.stat(tmp_path / "secrets").st_mode & 0o777 == 0o700
    assert os.stat(private_path).st_mode & 0o777 == 0o444
    assert os.stat(tmp_path / ".env").st_mode & 0o777 == 0o600

    run_keygen(tmp_path)
    assert private_path.read_bytes() == first_private
    assert public_path.read_bytes() == first_public


def test_key_generation_migrates_existing_env_key_pair(tmp_path):
    key = Ed25519PrivateKey.generate()
    private = base64.b64encode(key.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    public = base64.b64encode(key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo))
    (tmp_path / ".env").write_text(
        f"POSTGRES_PASSWORD=local-test\nJWT_PRIVATE_KEY_B64={private.decode()}\nJWT_PUBLIC_KEY_B64={public.decode()}\n",
        encoding="utf-8",
    )

    run_keygen(tmp_path)

    assert (tmp_path / "secrets" / "jwt_private_key.b64").read_bytes() == private
    assert (tmp_path / "secrets" / "jwt_public_key.b64").read_bytes() == public
    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "JWT_PRIVATE_KEY_B64=\n" in env_text
    assert "JWT_PUBLIC_KEY_B64=\n" in env_text
    assert private.decode() not in env_text
    assert public.decode() not in env_text


def test_wait_for_database_retries_until_available(monkeypatch):
    original_connect = engine.connect
    attempts = 0

    def connect_after_one_failure():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise OperationalError("connect", {}, RuntimeError("not ready"))
        return original_connect()

    monkeypatch.setattr(engine, "connect", connect_after_one_failure)
    wait_for_database(max_attempts=2, retry_interval=0)
    assert attempts == 2


def test_wait_for_database_has_a_bounded_failure(monkeypatch):
    monkeypatch.setattr(engine, "connect", lambda: (_ for _ in ()).throw(OperationalError("connect", {}, RuntimeError("offline"))))

    try:
        wait_for_database(max_attempts=1, retry_interval=0)
    except RuntimeError as error:
        assert str(error) == "Database connection was not established"
    else:
        raise AssertionError("wait_for_database must fail after exhausting attempts")
