"""Preserve duplicate-first and rollback behavior of staff account seeding."""

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import provisioning
from app.db.models import User
from app.domain.types import UserRole


def test_duplicate_staff_seed_never_derives_a_second_hash(db_engine, monkeypatch):
    monkeypatch.setattr(provisioning, "SessionLocal", sessionmaker(bind=db_engine))
    calls = []
    def derive():
        calls.append(True)
        return "unused-test-hash"
    assert provisioning.create_staff_account("staff@example.com", "First", derive, UserRole.admin)
    assert not provisioning.create_staff_account("staff@example.com", "Second", derive, UserRole.manager)
    assert calls == [True]
    with Session(db_engine) as db:
        user = db.scalar(select(User))
        assert (user.name, user.role) == ("First", UserRole.admin)


def test_hash_failure_leaves_no_staff_account(db_engine, monkeypatch):
    monkeypatch.setattr(provisioning, "SessionLocal", sessionmaker(bind=db_engine))
    def fail():
        raise RuntimeError("Simulated hashing failure")
    with pytest.raises(RuntimeError, match="Simulated hashing failure"):
        provisioning.create_staff_account("staff@example.com", "First", fail, UserRole.admin)
    with Session(db_engine) as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0
