"""HTTP regression coverage for authentication, administration and middleware."""

import json
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pyotp
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import AuditEvent, FAQ, Ticket, TicketStatus, User, UserRole
from app.security.mfa import encrypt_secret
from app.security.tokens import create_session
from app.security.passwords import hash_password

PASSWORD = "test-password-long-enough"
PUBLIC_USER_FIELDS = {"id", "email", "name", "role", "telegram_username", "is_active",
                      "can_manage_tickets", "can_manage_help_center"}


@pytest.fixture(scope="session")
def password_digest():
    return hash_password(PASSWORD)


@pytest.fixture
def account_users(db_engine, password_digest):
    with Session(db_engine, expire_on_commit=False) as db:
        users = {role: User(email=f"{role}@example.com", name=role.title(), password_hash=password_digest,
                            role=UserRole(role), can_manage_tickets=role == "manager")
                 for role in ("customer", "manager", "admin")}
        db.add_all(users.values())
        db.commit()
        return users


def csrf_headers(client):
    return {"X-CSRF-Token": client.get("/api/auth/csrf").json()["csrf_token"]}


def authenticate(client, user):
    client.cookies.clear()
    client.cookies.set("support_session", create_session(user, mfa_verified=user.role == UserRole.admin))
    return csrf_headers(client)


def login(client, email, password=PASSWORD):
    return client.post("/api/auth/login", headers=csrf_headers(client),
                       json={"email": email, "password": password})


def test_login_returns_only_public_profile(client, account_users):
    for role in ("customer", "manager"):
        client.cookies.clear()
        response = login(client, account_users[role].email)
        assert response.status_code == 200
        assert set(response.json()) == PUBLIC_USER_FIELDS
        assert response.json()["role"] == role
        assert client.get("/api/auth/me").json() == response.json()


def test_login_failure_and_inactive_user_contract(client, account_users, db_engine):
    assert login(client, "absent@example.com").json() == {"detail": "Invalid email or password"}
    assert login(client, account_users["customer"].email, "wrong-password").status_code == 401
    with Session(db_engine) as db:
        db.get(User, account_users["customer"].id).is_active = False
        db.commit()
    response = login(client, account_users["customer"].email)
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid email or password"}
    assert client.get("/api/auth/me").status_code == 401


def test_cookie_logout_and_bearer_contract(client, account_users):
    response = login(client, account_users["customer"].email)
    session_cookie = next(value for value in response.headers.get_list("set-cookie") if value.startswith("support_session="))
    assert "HttpOnly" in session_cookie
    assert "SameSite=strict" in session_cookie
    assert "Max-Age=28800" in session_cookie
    assert "Path=/" in session_cookie
    assert client.post("/api/auth/logout", headers=csrf_headers(client)).json() == {"ok": True}
    assert client.get("/api/auth/me").status_code == 401
    token = create_session(account_users["customer"])
    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["id"] == str(account_users["customer"].id)


def test_csrf_and_origin_denials(client, account_users):
    headers = authenticate(client, account_users["admin"])
    body = {"is_active": False}
    path = f"/api/admin/users/{account_users['customer'].id}"
    assert client.patch(path, json=body).json() == {"detail": "CSRF validation failed"}
    response = client.patch(path, headers={**headers, "Origin": "https://untrusted.example"}, json=body)
    assert response.status_code == 403
    assert response.json() == {"detail": "Untrusted request origin"}


def test_middleware_headers_hosts_and_cors(client):
    response = client.get("/api/health")
    assert response.json() == {"status": "ok"}
    expected = {"x-content-type-options": "nosniff", "x-frame-options": "DENY",
                "referrer-policy": "strict-origin-when-cross-origin",
                "permissions-policy": "camera=(), microphone=(), geolocation=()", "cache-control": "no-store"}
    for name, value in expected.items():
        assert response.headers[name] == value
    assert client.get("/api/health", headers={"Host": "untrusted.example"}).status_code == 400
    preflight = client.options("/api/tickets", headers={"Origin": "http://testserver",
                               "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "x-csrf-token"})
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == "http://testserver"
    assert preflight.headers["access-control-allow-credentials"] == "true"


@pytest.mark.parametrize("role", ["customer", "manager"])
def test_every_admin_route_rejects_non_admin(client, account_users, role):
    headers = authenticate(client, account_users[role])
    item = str(account_users["customer"].id)
    responses = [
        client.get("/api/admin/users"), client.get("/api/admin/analytics/managers"), client.get("/api/admin/audit"),
        client.post("/api/admin/managers", headers=headers,
                    json={"name": "New", "email": "new@example.com", "password": PASSWORD}),
        client.patch(f"/api/admin/managers/{item}", headers=headers, json={"can_manage_tickets": True}),
        client.patch(f"/api/admin/users/{item}", headers=headers, json={"is_active": False}),
        client.post("/api/admin/help-center/import", headers={**headers, "Content-Type": "text/csv"},
                    content="question,answer,category\nQuestion?,Answer,General\n"),
    ]
    assert [response.status_code for response in responses] == [403] * 7


def test_admin_mfa_setup_replay_and_recovery_flow(client, account_users, db_engine, monkeypatch, mfa_time):
    monkeypatch.setattr(settings, "mfa_encryption_key", Fernet.generate_key().decode())
    response = login(client, account_users["admin"].email)
    assert response.json() == {"mfa_required": True, "setup_required": True}
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/admin/mfa/challenge").json() == {"setup_required": True}
    headers = csrf_headers(client)
    assert client.post("/api/auth/admin/mfa/verify-setup", headers=headers, json={"code": "123456"}).status_code == 409
    setup = client.post("/api/auth/admin/mfa/setup", headers=headers)
    assert setup.status_code == 200
    secret = setup.json()["secret"]
    assert setup.json()["otpauth_uri"].startswith("otpauth://totp/")
    code = pyotp.TOTP(secret).at(mfa_time)
    verified = client.post("/api/auth/admin/mfa/verify-setup", headers=headers, json={"code": code})
    assert verified.status_code == 200
    assert set(verified.json()["user"]) == PUBLIC_USER_FIELDS
    recovery = verified.json()["recovery_codes"]
    assert len(recovery) == len(set(recovery)) == 10
    assert client.get("/api/auth/me").json()["role"] == "admin"
    with Session(db_engine) as db:
        user = db.get(User, account_users["admin"].id)
        assert user.mfa_enabled is True
        assert user.mfa_secret_encrypted != secret
        assert len(json.loads(user.mfa_recovery_hashes)) == 10
    client.cookies.clear()
    assert login(client, account_users["admin"].email).json() == {"mfa_required": True, "setup_required": False}
    assert client.get("/api/auth/admin/mfa/challenge").json() == {"setup_required": False}
    headers = csrf_headers(client)
    replay = client.post("/api/auth/admin/mfa/verify", headers=headers, json={"code": code})
    assert replay.status_code == 401
    assert replay.json() == {"detail": "Invalid or already used verification code"}
    recovered = client.post("/api/auth/admin/mfa/verify", headers=headers, json={"code": recovery[0]})
    assert recovered.status_code == 200
    assert set(recovered.json()) == PUBLIC_USER_FIELDS
    client.cookies.clear()
    assert login(client, account_users["admin"].email).status_code == 200
    replay = client.post("/api/auth/admin/mfa/verify", headers=csrf_headers(client), json={"code": recovery[0]})
    assert replay.status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    with Session(db_engine) as db:
        assert len(json.loads(db.get(User, account_users["admin"].id).mfa_recovery_hashes)) == 9


@pytest.mark.parametrize("enrolled", [False, True])
@pytest.mark.parametrize("offset", [-1, 30])
def test_mfa_rejects_adjacent_intervals(client, account_users, db_engine, monkeypatch, mfa_time, enrolled, offset):
    monkeypatch.setattr(settings, "mfa_encryption_key", Fernet.generate_key().decode())
    totp = pyotp.TOTP("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ")
    admin = account_users["admin"]
    with Session(db_engine) as db:
        user = db.get(User, admin.id)
        user.mfa_enabled = enrolled
        user.mfa_secret_encrypted = encrypt_secret(totp.secret)
        db.commit()

    assert login(client, admin.email).json()["setup_required"] is not enrolled
    path = "/api/auth/admin/mfa/verify" if enrolled else "/api/auth/admin/mfa/verify-setup"
    headers = csrf_headers(client)
    adjacent = totp.at(mfa_time + timedelta(seconds=offset))
    assert client.post(path, headers=headers, json={"code": adjacent}).status_code == 401
    assert client.get("/api/auth/me").status_code == 401
    assert client.post(path, headers=headers, json={"code": totp.at(mfa_time)}).status_code == 200


def test_mfa_setup_requires_configuration(client, account_users, monkeypatch):
    monkeypatch.setattr(settings, "mfa_encryption_key", "")
    login(client, account_users["admin"].email)
    response = client.post("/api/auth/admin/mfa/setup", headers=csrf_headers(client))
    assert response.status_code == 503
    assert response.json() == {"detail": "Administrator MFA is not configured"}


def test_mfa_challenge_rejects_non_admin_and_missing_challenge(client, account_users):
    authenticate(client, account_users["customer"])
    response = client.post("/api/auth/admin/mfa/setup", headers=csrf_headers(client))
    assert response.status_code == 401
    assert response.json() == {"detail": "Administrator verification required"}


def test_admin_updates_noop_duplicate_and_role_boundaries(client, account_users, db_engine):
    headers = authenticate(client, account_users["admin"])
    manager_id = account_users["manager"].id
    customer_id = account_users["customer"].id
    response = client.post("/api/admin/managers", headers=headers,
                           json={"email": account_users["manager"].email, "name": "Duplicate", "password": PASSWORD})
    assert response.status_code == 409
    assert response.json() == {"detail": "An account with this email already exists"}
    assert client.patch(f"/api/admin/managers/{manager_id}", headers=headers, json={}).status_code == 422
    assert client.patch(f"/api/admin/managers/{manager_id}", headers=headers, json={"can_manage_tickets": None}).status_code == 422
    assert client.patch(f"/api/admin/managers/{customer_id}", headers=headers, json={"is_active": False}).status_code == 404
    assert client.patch(f"/api/admin/users/{manager_id}", headers=headers, json={"is_active": False}).status_code == 404
    assert client.patch(f"/api/admin/managers/{manager_id}", headers=headers, json={"can_manage_tickets": True}).status_code == 200
    assert client.patch(f"/api/admin/users/{customer_id}", headers=headers, json={"is_active": True}).status_code == 200
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0
    response = client.patch(f"/api/admin/managers/{manager_id}", headers=headers, json={"can_manage_help_center": True})
    assert response.status_code == 200
    with Session(db_engine) as db:
        event = db.scalar(select(AuditEvent))
        assert event.action == "manager.updated"
        assert event.details == {"can_manage_help_center": {"from": False, "to": True}}


def test_admin_lists_analytics_and_audit_cursor(client, account_users, db_engine):
    now = datetime.now(timezone.utc)
    with Session(db_engine, expire_on_commit=False) as db:
        db.add_all(Ticket(customer_id=account_users["customer"].id, assignee_id=account_users["manager"].id,
                          subject="Example", status=status) for status in TicketStatus)
        events = [AuditEvent(actor_id=account_users["admin"].id, actor_name="Admin", action="example", target_type="user",
                             details={}, created_at=now + timedelta(seconds=i)) for i in range(3)]
        db.add_all(events)
        db.commit()
    authenticate(client, account_users["admin"])
    users = client.get("/api/admin/users?search=customer&limit=1")
    assert users.status_code == 200
    assert [row["id"] for row in users.json()] == [str(account_users["customer"].id)]
    stats = client.get("/api/admin/analytics/managers").json()
    assert len(stats) == 1
    assert {key: stats[0][key] for key in ("total", "open", "in_progress", "waiting_customer", "resolved")} == {
        "total": 4, "open": 1, "in_progress": 1, "waiting_customer": 1, "resolved": 1}
    page = client.get("/api/admin/audit?limit=2").json()
    assert [row["id"] for row in page] == [str(events[2].id), str(events[1].id)]
    next_page = client.get(f"/api/admin/audit?limit=2&before={events[1].id}").json()
    assert [row["id"] for row in next_page] == [str(events[0].id)]
    assert len(client.get(f"/api/admin/audit?before={uuid4()}").json()) == 3


@pytest.mark.parametrize("body, expected", [
    ("question,answer,category\n", 422),
    ("question,answer,category,extra\nQuestion?,Answer,General,x\n", 422),
    ("question,answer,category\nQuestion?,Answer\n", 422),
    ("question,answer,category,is_published\nQuestion?,Answer,General,maybe\n", 422),
    ("question,answer,category\nQuestion?,Answer,General\nx,a,General\n", 422),
    (b"question,answer,category\n\xff", 422),
    ("question,answer,category\n" + "Question?,Answer,General\n" * 301, 413),
])
def test_csv_invalid_input_has_no_partial_writes(client, account_users, db_engine, body, expected):
    response = client.post("/api/admin/help-center/import", content=body,
                           headers={**authenticate(client, account_users["admin"]), "Content-Type": "text/csv"})
    assert response.status_code == expected
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(FAQ)) == 0
        assert db.scalar(select(func.count()).select_from(AuditEvent)) == 0


def test_csv_duplicate_and_publication_behavior(client, account_users, db_engine):
    headers = {**authenticate(client, account_users["admin"]), "Content-Type": "text/csv"}
    body = "question,answer,category,is_published\nQuestion?,Answer,General,no\nQUESTION?,Second answer,GENERAL,yes\nOther question?,Other answer,General,1\n"
    response = client.post("/api/admin/help-center/import", headers=headers, content=body)
    assert response.status_code == 200
    assert response.json() == {"created": 2, "skipped_duplicates": 1}
    response = client.post("/api/admin/help-center/import", headers=headers, content=body)
    assert response.json() == {"created": 0, "skipped_duplicates": 3}
    public = client.get("/api/faq").json()
    assert len(public) == 1
    assert public[0]["question"] == "Other question?"
