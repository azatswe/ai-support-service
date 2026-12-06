"""Keep internal account snapshots safe to inspect without changing their fields."""

from datetime import datetime, timezone
from uuid import uuid4

from app.domain.records import Account
from app.domain.types import UserRole


def test_account_repr_omits_sensitive_fields():
    account = Account(
        id=uuid4(), email="test@example.com", name="Test", telegram_username=None,
        password_hash="password-hash-sentinel", role=UserRole.admin, is_active=True,
        can_manage_tickets=False, can_manage_help_center=False, mfa_enabled=True,
        mfa_secret_encrypted="encrypted-secret-sentinel", mfa_recovery_hashes="recovery-hashes-sentinel",
        mfa_last_counter=1, created_at=datetime.now(timezone.utc),
    )
    rendered = repr(account)
    for field in ("password_hash", "mfa_secret_encrypted", "mfa_recovery_hashes"):
        assert field not in rendered
        assert getattr(account, field) not in rendered
    assert account.email in rendered
