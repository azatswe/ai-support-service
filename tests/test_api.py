from uuid import UUID
from datetime import datetime, timedelta, timezone

import jwt
from sqlalchemy.orm import sessionmaker

from app.db.models import Ticket, TicketStatus, User, UserRole
from app.security.tokens import JWT_AUDIENCE, JWT_ISSUER, JWT_PRIVATE_KEY, create_session
from app.security.passwords import hash_password


def csrf(client):
    return client.get("/api/auth/csrf").json()["csrf_token"]


def register(client, email="customer@example.com", telegram_username=None):
    token = csrf(client)
    data = {"email": email, "name": "Customer", "password": "customer-password-long"}
    if telegram_username is not None:
        data["telegram_username"] = telegram_username
    return client.post("/api/auth/register", headers={"X-CSRF-Token": token}, json=data)


def test_registration_rejects_submitted_role_and_requires_csrf(client):
    token = csrf(client)
    response = client.post("/api/auth/register", headers={"X-CSRF-Token": token}, json={"email": "customer@example.com", "name": "Customer", "password": "customer-password-long", "role": "manager"})
    assert response.status_code == 422
    response = register(client)
    assert response.status_code == 201
    assert response.json()["role"] == "customer"


def test_registration_normalizes_optional_telegram_username(client):
    response = register(client, telegram_username=" @Example_User ")
    assert response.status_code == 201
    assert response.json()["telegram_username"] == "@example_user"
    assert register(client, "second@example.com", "@example_user").status_code == 409
    assert register(client, "third@example.com", "@bad").status_code == 422


def test_manager_endpoints_reject_customer(client):
    assert register(client).status_code == 201
    assert client.get("/api/manager/tickets").status_code == 403


def test_every_manager_route_rejects_customer(client):
    assert register(client).status_code == 201
    token = csrf(client)
    headers = {"X-CSRF-Token": token}
    faq = {"question": "How can I get help?", "answer": "Contact support", "category": "General", "is_published": True}
    responses = [
        client.get("/api/manager/tickets"),
        client.patch("/api/manager/tickets/00000000-0000-0000-0000-000000000001", headers=headers, json={"status": "resolved"}),
        client.get("/api/manager/faqs"),
        client.post("/api/manager/faqs", headers=headers, json=faq),
        client.put("/api/manager/faqs/00000000-0000-0000-0000-000000000001", headers=headers, json=faq),
    ]
    assert [response.status_code for response in responses] == [403] * 5


def test_role_claim_does_not_override_database_role(client):
    assert register(client).status_code == 201
    user_id = client.get("/api/auth/me").json()["id"]
    now = datetime.now(timezone.utc)
    token = jwt.encode({"sub": user_id, "role": "manager", "iat": now, "exp": now + timedelta(hours=1), "iss": JWT_ISSUER, "aud": JWT_AUDIENCE}, JWT_PRIVATE_KEY, algorithm="EdDSA")
    client.cookies.delete("support_session")
    client.cookies.set("support_session", token)
    assert client.get("/api/manager/tickets").status_code == 403


def test_hs256_tokens_are_rejected(client, db_engine):
    manager = User(email="manager@example.com", name="Manager", password_hash=hash_password("manager-password-long"), role=UserRole.manager)
    testing_session = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    with testing_session.begin() as session:
        session.add(manager)
        session.flush()
        manager_id = str(manager.id)
    now = datetime.now(timezone.utc)
    forged = jwt.encode({"sub": manager_id, "iat": now, "exp": now + timedelta(hours=1), "iss": JWT_ISSUER, "aud": JWT_AUDIENCE}, "attacker-controlled-key-for-test-not-secret", algorithm="HS256")
    client.cookies.set("support_session", forged)
    assert client.get("/api/manager/tickets").status_code == 401


def test_customer_cannot_read_another_customers_ticket(client):
    assert register(client, "first@example.com").status_code == 201
    token = csrf(client)
    ticket = client.post("/api/tickets", headers={"X-CSRF-Token": token}, json={"subject": "Billing issue", "message": "Please check this invoice"})
    assert ticket.status_code == 201
    ticket_id = ticket.json()["id"]
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    assert register(client, "second@example.com").status_code == 201
    response = client.get(f"/api/tickets/{ticket_id}/messages")
    assert response.status_code == 404


def test_unknown_chat_question_creates_ticket(client, db_engine):
    assert register(client).status_code == 201
    token = csrf(client)
    response = client.post("/api/chat/messages", headers={"X-CSRF-Token": token}, json={"message": "Please help me with my custom issue"})
    assert response.status_code == 200
    result = response.json()
    assert result["escalated"] is True
    assert UUID(result["ticket_id"])
    with db_engine.connect() as connection:
        assert connection.execute(Ticket.__table__.select()).fetchone() is not None


def test_customer_thread_cannot_be_reused_by_another_customer(client):
    assert register(client, "first@example.com").status_code == 201
    token = csrf(client)
    first = client.post("/api/chat/messages", headers={"X-CSRF-Token": token}, json={"message": "Please contact a manager"}).json()
    client.cookies.clear()
    client.headers.pop("X-CSRF-Token", None)
    assert register(client, "second@example.com").status_code == 201
    token = csrf(client)
    response = client.post("/api/chat/messages", headers={"X-CSRF-Token": token}, json={"message": "Continue", "thread_id": first["thread_id"]})
    assert response.status_code == 404


def test_manager_can_assign_and_update_a_ticket(client, db_engine):
    token = csrf(client)
    manager = User(email="manager@example.com", name="Manager", password_hash=hash_password("manager-password-long"), role=UserRole.manager, can_manage_tickets=True)
    customer = User(email="customer@example.com", name="Customer", password_hash=hash_password("customer-password-long"), role=UserRole.customer)
    testing_session = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    with testing_session.begin() as session:
        session.add_all([manager, customer])
        session.flush()
        ticket = Ticket(customer_id=customer.id, subject="Account access", status=TicketStatus.open)
        session.add(ticket)
        session.flush()
        ticket_id = ticket.id
    client.cookies.set("support_session", create_session(manager))
    response = client.patch(f"/api/manager/tickets/{ticket_id}", headers={"X-CSRF-Token": token}, json={"status": "in_progress", "assignee_id": str(manager.id)})
    assert response.status_code == 200
    assert response.json()["status"] == "in_progress"
    assert response.json()["assignee_id"] == str(manager.id)


def test_customer_cannot_access_admin_routes(client):
    assert register(client).status_code == 201
    assert client.get("/api/admin/users").status_code == 403


def test_admin_can_create_manager_manage_customer_and_import_help_center(client, db_engine):
    testing_session = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    admin = User(email="admin@example.com", name="Admin", password_hash=hash_password("admin-password-long"), role=UserRole.admin)
    with testing_session.begin() as session:
        session.add(admin)

    customer = register(client, "customer@example.com", "@customer_name")
    assert customer.status_code == 201
    token = csrf(client)
    headers = {"X-CSRF-Token": token}
    client.cookies.delete("support_session")
    client.cookies.set("support_session", create_session(admin, mfa_verified=True))
    listed = client.get("/api/admin/users?search=customer")
    assert listed.status_code == 200
    assert listed.json()[0]["telegram_username"] == "@customer_name"
    customer_id = listed.json()[0]["id"]

    created = client.post("/api/admin/managers", headers=headers, json={
        "email": "manager@example.com", "name": "Manager", "password": "manager-password-long",
        "can_manage_tickets": True, "can_manage_help_center": False,
    })
    assert created.status_code == 201
    manager_id = created.json()["id"]
    assert created.json()["can_manage_tickets"] is True
    assert created.json()["can_manage_help_center"] is False
    csrf_cookie = client.cookies.get("support_csrf")
    with testing_session() as session:
        manager_user = session.get(User, UUID(manager_id))
        manager_token = create_session(manager_user)
    client.cookies.clear()
    client.cookies.set("support_csrf", csrf_cookie)
    client.cookies.set("support_session", manager_token)
    assert client.get("/api/auth/me").json()["role"] == "manager"
    assert client.get("/api/auth/me").json()["can_manage_help_center"] is False
    assert client.get("/api/manager/tickets").status_code == 200
    assert client.get("/api/manager/faqs").status_code == 403
    client.cookies.clear()
    client.cookies.set("support_csrf", csrf_cookie)
    client.cookies.set("support_session", create_session(admin, mfa_verified=True))
    assert client.patch(f"/api/admin/managers/{manager_id}", headers=headers, json={"can_manage_help_center": True}).json()["can_manage_help_center"] is True

    disabled = client.patch(f"/api/admin/users/{customer_id}", headers=headers, json={"is_active": False})
    assert disabled.status_code == 200
    assert disabled.json()["is_active"] is False

    imported = client.post("/api/admin/help-center/import", content="question,answer,category\nHow can I login?,Use the login page,Accounts\n", headers={**headers, "Content-Type": "text/csv"})
    assert imported.status_code == 200
    assert imported.json() == {"created": 1, "skipped_duplicates": 0}
    duplicate = client.post("/api/admin/help-center/import", content="question,answer,category\nHow can I login?,Another answer,Accounts\n", headers={**headers, "Content-Type": "text/csv"})
    assert duplicate.json() == {"created": 0, "skipped_duplicates": 1}


def test_help_center_only_manager_cannot_read_customer_tickets(client, db_engine):
    testing_session = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    manager = User(email="manager@example.com", name="Manager", password_hash=hash_password("manager-password-long"), role=UserRole.manager, can_manage_help_center=True)
    customer = User(email="customer@example.com", name="Customer", password_hash=hash_password("customer-password-long"), role=UserRole.customer)
    with testing_session.begin() as session:
        session.add_all([manager, customer])
        session.flush()
        ticket = Ticket(customer_id=customer.id, subject="Private customer issue", status=TicketStatus.open)
        session.add(ticket)
        session.flush()
        ticket_id = ticket.id
    client.cookies.set("support_session", create_session(manager))
    assert client.get(f"/api/tickets/{ticket_id}/messages").status_code == 403


def test_admin_import_rejects_bad_csv_and_oversized_csv(client, db_engine):
    testing_session = sessionmaker(bind=db_engine, autoflush=False, expire_on_commit=False)
    admin = User(email="admin@example.com", name="Admin", password_hash=hash_password("admin-password-long"), role=UserRole.admin)
    with testing_session.begin() as session:
        session.add(admin)
    client.cookies.set("support_session", create_session(admin, mfa_verified=True))
    token = csrf(client)
    headers = {"X-CSRF-Token": token, "Content-Type": "text/csv"}
    assert client.post("/api/admin/help-center/import", headers=headers, content="question,answer\nq,a\n").status_code == 422
    assert client.post("/api/admin/help-center/import", headers=headers, content="question,answer,category\n" + ("x" * 49 * 1024)).status_code == 413
