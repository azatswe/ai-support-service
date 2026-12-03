from typing import Any

from sqlalchemy.orm import Session

from app.domain import Actor
from app.models import AuditEvent, User


def record_audit(
    db: Session,
    actor: User | Actor,
    action: str,
    target_type: str,
    target_id: object | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Add a minimal audit row to the caller's transaction; never store secrets or message bodies."""
    db.add(AuditEvent(
        actor_id=actor.id,
        actor_name=actor.name,
        action=action,
        target_type=target_type,
        target_id=str(target_id) if target_id is not None else None,
        details=details or {},
    ))
