import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditLog


def record(
    db: Session,
    actor_id: uuid.UUID | None,
    action: str,
    target_user_id: uuid.UUID | None = None,
    detail: dict[str, Any] | None = None,
) -> None:
    """Ghi lại một hành động của admin. Commit cùng transaction với hành động đó."""
    db.add(AuditLog(actor_id=actor_id, action=action, target_user_id=target_user_id, detail=detail))
