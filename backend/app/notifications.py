"""Logic gửi thông báo, tách khỏi Celery để dễ test.

Luồng:
    Beat (mỗi 30s) ──► claim_due_reminders()   : khoá + đánh dấu "queued" các reminder đến hạn
                  └──► mỗi id một task send_reminder ──► deliver_reminder()

Chống gửi trùng (kể cả khi chạy nhiều worker, hoặc Beat lỡ chạy 2 bản):
  1. claim dùng `FOR UPDATE SKIP LOCKED`: hai tiến trình không bao giờ lấy cùng một dòng.
  2. deliver khoá dòng và chỉ gửi khi status còn là "queued", gửi xong đổi thành "sent".
"""

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, or_, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import (
    CHANNEL_TELEGRAM,
    CHANNEL_WEBPUSH,
    REMINDER_FAILED,
    REMINDER_PENDING,
    REMINDER_QUEUED,
    REMINDER_SENT,
    NotificationChannel,
    NotificationLog,
    Reminder,
    User,
)
from app.webpush import SubscriptionGone

log = logging.getLogger(__name__)

# Mỗi loại kênh một hàm gửi: (address, text) -> None, lỗi thì raise.
Sender = Callable[[str, str], None]


def default_senders() -> dict[str, Sender]:
    from app import telegram, webpush

    return {CHANNEL_TELEGRAM: telegram.send_message, CHANNEL_WEBPUSH: webpush.send}


@dataclass
class SendResult:
    sent: int = 0
    failed: int = 0
    errors: list[str] | None = None

    @property
    def any_success(self) -> bool:
        return self.sent > 0


def send_to_user(
    db: Session,
    user: User,
    text: str,
    kind: str,
    senders: dict[str, Sender],
    reminder_id: uuid.UUID | None = None,
) -> SendResult:
    """Gửi tới mọi kênh đã xác minh của user; mỗi lần gửi ghi 1 dòng notification_logs."""
    result = SendResult(errors=[])
    channels = db.scalars(
        select(NotificationChannel).where(
            NotificationChannel.user_id == user.id, NotificationChannel.verified_at.is_not(None)
        )
    ).all()

    if not channels:
        result.failed = 1
        result.errors.append("user has no verified notification channel")
        db.add(
            NotificationLog(
                user_id=user.id,
                reminder_id=reminder_id,
                kind=kind,
                channel_type=None,
                status="failed",
                error="no verified channel",
            )
        )
        return result

    for channel in channels:
        sender = senders.get(channel.type)
        error: str | None = None
        if sender is None:
            error = f"channel type '{channel.type}' not supported yet"
        else:
            try:
                sender(channel.address, text)
            except SubscriptionGone as exc:
                # Thiết bị đã gỡ app / tắt quyền: xoá kênh để lần sau không gửi vô ích nữa.
                error = f"{exc} (channel removed)"
                db.delete(channel)
            except Exception as exc:  # lỗi mạng, bot bị chặn...: ghi log, không làm sập worker
                error = str(exc)[:500] or exc.__class__.__name__

        if error is None:
            result.sent += 1
        else:
            result.failed += 1
            result.errors.append(error)
        db.add(
            NotificationLog(
                user_id=user.id,
                reminder_id=reminder_id,
                kind=kind,
                channel_type=channel.type,
                status="sent" if error is None else "failed",
                error=error,
            )
        )
    return result


def format_reminder(reminder: Reminder, user: User) -> str:
    from zoneinfo import ZoneInfo

    local = reminder.due_at.astimezone(ZoneInfo(user.timezone))
    when = local.strftime("%d/%m/%Y") if reminder.all_day else local.strftime("%H:%M %d/%m/%Y")
    lines = [f"⏰ {reminder.title}", f"🗓 {when}"]
    if reminder.note:
        lines.append(f"📝 {reminder.note}")
    return "\n".join(lines)


def claim_due_reminders(
    db: Session, now: datetime | None = None, limit: int = 500
) -> list[uuid.UUID]:
    """Lấy các reminder đến hạn, đánh dấu "queued", trả về danh sách id. Tự commit.

    Cũng nhặt lại reminder "queued" quá lâu: worker có thể đã chết giữa chừng,
    hoặc Redis mất job. Postgres là nguồn sự thật nên không reminder nào bị bỏ sót.
    """
    settings = get_settings()
    now = now or datetime.now(UTC)
    stuck_before = now - timedelta(minutes=settings.stuck_queued_minutes)

    due = (
        select(Reminder.id)
        .where(
            or_(
                and_(Reminder.status == REMINDER_PENDING, Reminder.fire_at <= now),
                and_(Reminder.status == REMINDER_QUEUED, Reminder.queued_at < stuck_before),
            )
        )
        .order_by(Reminder.fire_at)
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    ids = db.scalars(
        update(Reminder)
        .where(Reminder.id.in_(due.scalar_subquery()))
        .values(status=REMINDER_QUEUED, queued_at=now)
        .returning(Reminder.id)
        .execution_options(synchronize_session=False)
    ).all()
    db.commit()
    return list(ids)


def deliver_reminder(
    db: Session, reminder_id: uuid.UUID, senders: dict[str, Sender], now: datetime | None = None
) -> str:
    """Gửi một reminder. Trả về kết quả dạng chuỗi (để log/test). Tự commit."""
    settings = get_settings()
    now = now or datetime.now(UTC)

    reminder = db.scalar(select(Reminder).where(Reminder.id == reminder_id).with_for_update())
    if reminder is None:
        db.rollback()
        return "skipped:deleted"
    if reminder.status != REMINDER_QUEUED:
        # Đã có worker khác gửi, hoặc user vừa sửa giờ (status quay về pending).
        db.rollback()
        return f"skipped:{reminder.status}"

    user = db.get(User, reminder.user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        reminder.status = REMINDER_FAILED
        db.add(
            NotificationLog(
                user_id=reminder.user_id,
                reminder_id=reminder.id,
                kind="reminder",
                status="failed",
                error="user locked or deleted",
            )
        )
        db.commit()
        return "failed:user_inactive"

    result = send_to_user(
        db, user, format_reminder(reminder, user), "reminder", senders, reminder.id
    )

    if result.any_success:
        reminder.status = REMINDER_SENT
        reminder.sent_at = now
        outcome = "sent"
    else:
        reminder.attempts += 1
        if reminder.attempts >= settings.max_send_attempts:
            reminder.status = REMINDER_FAILED
            outcome = "failed"
        else:
            # Thử lại sau: 1 phút, 2 phút, ... Beat sẽ nhặt lại khi tới giờ.
            reminder.status = REMINDER_PENDING
            reminder.fire_at = now + timedelta(minutes=reminder.attempts)
            outcome = "retry"
        log.warning("reminder %s not delivered (%s): %s", reminder.id, outcome, result.errors)

    reminder.queued_at = None
    db.commit()
    return outcome


def deliver_test(
    db: Session, user_id: uuid.UUID, message: str, senders: dict[str, Sender]
) -> SendResult:
    user = db.get(User, user_id)
    if user is None:
        return SendResult(failed=1, errors=["user not found"])
    result = send_to_user(db, user, message, "test", senders)
    db.commit()
    return result
