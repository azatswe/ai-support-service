"""Optional PostgreSQL checks for simultaneous MFA submissions."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.config import settings
from app.db.session import get_db
from app.main import app
from app.security.mfa import encrypt_secret, generate_recovery_codes, generate_secret
from app.db.models import User, UserRole
from app.security.tokens import create_mfa_challenge
from test_postgres_integration import postgres_engine  # noqa: F401


@pytest.mark.parametrize("mode", ["setup", "totp", "recovery"])
def test_mfa_submission_is_consumed_once(postgres_engine, monkeypatch, mode, mfa_time):
    monkeypatch.setattr(settings, "mfa_encryption_key", Fernet.generate_key().decode())
    secret = generate_secret()
    recovery, hashes = generate_recovery_codes()
    with Session(postgres_engine, expire_on_commit=False) as db:
        user = User(email="mfa@example.com", name="MFA", password_hash="unused", role=UserRole.admin,
                    mfa_enabled=mode != "setup", mfa_secret_encrypted=encrypt_secret(secret),
                    mfa_recovery_hashes=hashes if mode == "recovery" else None)
        db.add(user)
        db.commit()
        user_id = user.id
        challenge = create_mfa_challenge(user, setup_required=mode == "setup")
    code = recovery[0] if mode == "recovery" else pyotp.TOTP(secret).at(mfa_time)
    ready = Barrier(2)

    def before_write(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("UPDATE USERS"):
            ready.wait(timeout=5)

    def override_db():
        with Session(postgres_engine, autoflush=False, expire_on_commit=False) as db:
            yield db

    def submit():
        with TestClient(app) as client:
            client.cookies.set("admin_mfa_challenge", challenge)
            csrf = client.get("/api/auth/csrf").json()["csrf_token"]
            suffix = "verify-setup" if mode == "setup" else "verify"
            response = client.post(f"/api/auth/admin/mfa/{suffix}", headers={"X-CSRF-Token": csrf}, json={"code": code})
            return response.status_code, client.get("/api/auth/me").status_code

    app.dependency_overrides[get_db] = override_db
    event.listen(postgres_engine, "before_cursor_execute", before_write)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit), pool.submit(submit)]
            results = [future.result(timeout=15) for future in futures]
    finally:
        event.remove(postgres_engine, "before_cursor_execute", before_write)
        app.dependency_overrides.pop(get_db, None)
    assert sorted(results) == [(200, 200), (401, 401)]
    with Session(postgres_engine) as db:
        user = db.get(User, user_id)
        assert user.mfa_enabled is True
        if mode == "recovery":
            assert len(json.loads(user.mfa_recovery_hashes)) == 9
        else:
            assert user.mfa_last_counter is not None
        if mode == "setup":
            assert len(json.loads(user.mfa_recovery_hashes)) == 10
