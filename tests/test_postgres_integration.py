"""Optional tests against an explicitly supplied, disposable PostgreSQL database."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import Session

from app.db.session import Base, get_db
from app.main import app
from app.db.models import AuditEvent, ChatMessage, Ticket, User, UserRole
from app.security.tokens import create_session


@pytest.fixture
def postgres_engine():
    """Own only a unique test schema; never create/drop tables in public."""
    url = os.environ.get("SUPPORT_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set SUPPORT_TEST_POSTGRES_URL to a disposable PostgreSQL database")
    schema = f"support_test_{uuid4().hex}"
    admin_engine = create_engine(url)
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema} -clock_timeout=5000 -cstatement_timeout=10000"})
    try:
        Base.metadata.create_all(engine)
        yield engine
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()


def test_simultaneous_contact_requests_share_one_ticket(postgres_engine):
    """Force the second request to reach the row lock while the first holds it."""
    with Session(postgres_engine, expire_on_commit=False) as db:
        user = User(email="concurrent@example.com", name="Concurrent", password_hash="unused", role=UserRole.customer)
        db.add(user)
        db.commit()
        token = create_session(user)
    first_locked = Event()
    second_waiting = Event()
    statements = []

    def before_query(connection, cursor, statement, parameters, context, executemany):
        if "FOR UPDATE" in statement.upper() and first_locked.is_set():
            second_waiting.set()

    def after_query(connection, cursor, statement, parameters, context, executemany):
        statements.append(statement)
        if "FOR UPDATE" in statement.upper() and not first_locked.is_set():
            first_locked.set()
            assert second_waiting.wait(5), "Second request did not reach the customer lock"

    def override_db():
        with Session(postgres_engine, autoflush=False, expire_on_commit=False) as db:
            yield db

    def contact():
        with TestClient(app) as client:
            client.cookies.set("support_session", token)
            csrf = client.get("/api/auth/csrf").json()["csrf_token"]
            return client.post("/api/chat/messages", headers={"X-CSRF-Token": csrf},
                               json={"message": "Связаться с менеджером"})

    app.dependency_overrides[get_db] = override_db
    event.listen(postgres_engine, "before_cursor_execute", before_query)
    event.listen(postgres_engine, "after_cursor_execute", after_query)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(contact)
            assert first_locked.wait(5), "First request did not acquire the customer lock"
            second = pool.submit(contact)
            results = [first.result(timeout=15), second.result(timeout=15)]
    finally:
        app.dependency_overrides.pop(get_db, None)
        event.remove(postgres_engine, "before_cursor_execute", before_query)
        event.remove(postgres_engine, "after_cursor_execute", after_query)
    assert [response.status_code for response in results] == [200, 200]
    assert results[0].json()["ticket_id"] == results[1].json()["ticket_id"]
    first_lock = next(i for i, sql in enumerate(statements) if "FOR UPDATE" in sql.upper())
    first_message = next(i for i, sql in enumerate(statements) if "INSERT INTO chat_messages" in sql)
    assert first_lock < first_message
    with Session(postgres_engine) as db:
        assert db.scalar(select(func.count()).select_from(Ticket)) == 1
        assert db.scalar(select(func.count()).select_from(ChatMessage)) == 4
        assert set(db.scalars(select(AuditEvent.action))) == {"ticket.created", "ticket.customer_contacted"}
