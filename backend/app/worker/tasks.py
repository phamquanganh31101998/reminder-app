"""Các Celery task: chỉ là lớp vỏ mỏng gọi sang app.notifications."""

import logging
import uuid

from app import notifications
from app.db import get_sessionmaker
from app.worker.celery_app import celery_app

log = logging.getLogger(__name__)


@celery_app.task(name="app.worker.tasks.scan_due_reminders")
def scan_due_reminders() -> int:
    with get_sessionmaker()() as db:
        ids = notifications.claim_due_reminders(db)
    for reminder_id in ids:
        send_reminder.delay(str(reminder_id))
    if ids:
        log.info("queued %d due reminder(s)", len(ids))
    return len(ids)


@celery_app.task(name="app.worker.tasks.send_reminder")
def send_reminder(reminder_id: str) -> str:
    with get_sessionmaker()() as db:
        outcome = notifications.deliver_reminder(
            db, uuid.UUID(reminder_id), notifications.default_senders()
        )
    log.info("reminder %s -> %s", reminder_id, outcome)
    return outcome


@celery_app.task(name="app.worker.tasks.send_test_notification")
def send_test_notification(user_id: str, message: str) -> dict:
    with get_sessionmaker()() as db:
        result = notifications.deliver_test(
            db, uuid.UUID(user_id), message, notifications.default_senders()
        )
    log.info("test notification to %s: sent=%d failed=%d", user_id, result.sent, result.failed)
    return {"sent": result.sent, "failed": result.failed}
