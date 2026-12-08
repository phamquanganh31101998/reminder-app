import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

# --- Giá trị hợp lệ cho các cột trạng thái -------------------------------------

ROLE_ADMIN = "admin"
ROLE_USER = "user"

# pending  : chờ đến fire_at
# queued   : Beat đã đẩy vào queue, worker chưa xử lý xong
# sent     : đã gửi thành công ít nhất qua 1 kênh
# failed   : gửi thất bại sau số lần thử tối đa (hoặc user không có kênh / bị khoá)
REMINDER_PENDING = "pending"
REMINDER_QUEUED = "queued"
REMINDER_SENT = "sent"
REMINDER_FAILED = "failed"

CHANNEL_TELEGRAM = "telegram"
CHANNEL_WEBPUSH = "webpush"


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _tz() -> DateTime:
    return DateTime(timezone=True)


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(320), unique=True)  # luôn lưu chữ thường
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(16), default=ROLE_USER)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)  # False = bị khoá
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Ho_Chi_Minh")
    created_at: Mapped[datetime] = mapped_column(_tz(), server_default=func.now())
    last_login_at: Mapped[datetime | None] = mapped_column(_tz())
    deleted_at: Mapped[datetime | None] = mapped_column(_tz())  # xoá mềm


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    # Chỉ lưu hash của token: lộ DB cũng không dùng được token.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(_tz())
    revoked_at: Mapped[datetime | None] = mapped_column(_tz())
    created_at: Mapped[datetime] = mapped_column(_tz(), server_default=func.now())

    __table_args__ = (Index("ix_refresh_tokens_user_id", "user_id"),)


class Reminder(Base):
    __tablename__ = "reminders"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200))
    note: Mapped[str | None] = mapped_column(Text)
    # Thời điểm của việc cần làm. Với reminder cả ngày: 00:00 ngày đó theo múi giờ user.
    due_at: Mapped[datetime] = mapped_column(_tz())
    all_day: Mapped[bool] = mapped_column(Boolean, default=False)
    # Thời điểm thực sự gửi noti = due_at đã áp dụng cấu hình
    # (giờ nhắc mặc định, nhắc trước X phút, giờ yên lặng). Beat quét theo cột này.
    fire_at: Mapped[datetime] = mapped_column(_tz())
    status: Mapped[str] = mapped_column(String(16), default=REMINDER_PENDING)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    queued_at: Mapped[datetime | None] = mapped_column(_tz())
    sent_at: Mapped[datetime | None] = mapped_column(_tz())
    created_at: Mapped[datetime] = mapped_column(_tz(), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        _tz(), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("ix_reminders_user_id", "user_id"),
        Index("ix_reminders_status_fire_at", "status", "fire_at"),
    )


class NotificationChannel(Base):
    __tablename__ = "notification_channels"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    type: Mapped[str] = mapped_column(String(16))  # telegram | webpush
    address: Mapped[str] = mapped_column(Text)  # telegram chat_id | webpush subscription JSON
    verified_at: Mapped[datetime | None] = mapped_column(_tz())
    created_at: Mapped[datetime] = mapped_column(_tz(), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("type", "address", name="uq_notification_channels_type_address"),
        Index("ix_notification_channels_user_id", "user_id"),
    )


class TelegramLinkCode(Base):
    __tablename__ = "telegram_link_codes"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = mapped_column(_tz())
    used_at: Mapped[datetime | None] = mapped_column(_tz())


class DefaultSetting(Base):
    __tablename__ = "default_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        _tz(), server_default=func.now(), onupdate=func.now()
    )


class UserSetting(Base):
    __tablename__ = "user_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(
        _tz(), server_default=func.now(), onupdate=func.now()
    )


class NotificationLog(Base):
    __tablename__ = "notification_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    reminder_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("reminders.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(16))  # reminder | test
    channel_type: Mapped[str | None] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))  # sent | failed
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(_tz(), server_default=func.now())

    __table_args__ = (Index("ix_notification_logs_user_id_created_at", "user_id", "created_at"),)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(64))  # vd: user.lock, settings.default.update
    target_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    detail: Mapped[dict | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(_tz(), server_default=func.now())

    __table_args__ = (Index("ix_audit_logs_created_at", "created_at"),)
