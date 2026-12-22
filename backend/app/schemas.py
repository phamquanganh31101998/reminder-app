import uuid
from datetime import date as Date
from datetime import datetime
from typing import Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    field_validator,
    model_validator,
)

from app.user_settings import EffectiveSettings


def _check_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("unknown timezone, e.g. Asia/Ho_Chi_Minh") from exc
    return value


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Auth ------------------------------------------------------------------------


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    timezone: str = "Asia/Ho_Chi_Minh"

    _tz = field_validator("timezone")(_check_timezone)


class LoginIn(BaseModel):
    # Không kiểm tra định dạng email khi đăng nhập: chỉ cần khớp với email đã lưu.
    email: str = Field(max_length=320)
    password: str = Field(max_length=128)


class RefreshIn(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int  # giây


# --- User ------------------------------------------------------------------------


class UserOut(ORM):
    id: uuid.UUID
    email: str
    role: str
    is_active: bool
    timezone: str
    created_at: datetime
    last_login_at: datetime | None


class MePatch(BaseModel):
    timezone: str | None = None

    @field_validator("timezone")
    @classmethod
    def _tz(cls, value: str | None) -> str | None:
        return _check_timezone(value) if value is not None else None


class SettingsOut(BaseModel):
    effective: EffectiveSettings  # giá trị đang áp dụng
    overrides: dict  # các key user đã ghi đè
    defaults: EffectiveSettings  # giá trị mặc định hệ thống


class ChannelOut(ORM):
    id: uuid.UUID
    type: str
    verified_at: datetime | None
    created_at: datetime


class TelegramLinkOut(BaseModel):
    code: str
    url: str | None  # None nếu chưa cấu hình TELEGRAM_BOT_USERNAME
    expires_at: datetime


class WebPushConfigOut(BaseModel):
    public_key: str  # applicationServerKey cho pushManager.subscribe()


class WebPushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


class WebPushSubscriptionIn(BaseModel):
    """Đúng dạng `PushSubscription.toJSON()` trình duyệt trả về."""

    endpoint: str = Field(min_length=1, max_length=1000)
    keys: WebPushKeys


class WebPushUnsubscribeIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=1000)


# --- Reminder --------------------------------------------------------------------


_DUE_AT_DESC = "Giờ cụ thể, bắt buộc có múi giờ. Không gửi kèm `date`."
_DATE_DESC = "Reminder cả ngày (nhắc theo giờ mặc định trong cấu hình). Không gửi kèm `due_at`."
_ONE_OF_ERROR = (
    "send either due_at (a specific time, e.g. 2026-12-10T09:00:00+07:00) "
    "or date (an all-day reminder, e.g. 2026-12-10), not both"
)


class ReminderCreate(BaseModel):
    """Gửi `due_at` (có múi giờ, vd 2026-12-10T09:00:00+07:00) HOẶC `date` (cả ngày)."""

    # Swagger lấy ví dụ đầu tiên làm body mẫu: chỉ có due_at, không có date.
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {"title": "Họp nhóm", "note": "Phòng 3", "due_at": "2026-12-10T09:00:00+07:00"},
                {"title": "Sinh nhật mẹ", "date": "2026-12-20"},
            ]
        }
    )

    title: str = Field(min_length=1, max_length=200)
    note: str | None = Field(default=None, max_length=5000)
    due_at: AwareDatetime | None = Field(default=None, description=_DUE_AT_DESC)
    date: Date | None = Field(default=None, description=_DATE_DESC)

    @model_validator(mode="after")
    def _one_time_field(self) -> Self:
        if (self.due_at is None) == (self.date is None):
            raise ValueError(_ONE_OF_ERROR)
        return self


class ReminderUpdate(BaseModel):
    """Chỉ gửi các trường muốn đổi."""

    model_config = ConfigDict(
        json_schema_extra={"examples": [{"due_at": "2026-12-10T10:30:00+07:00"}]}
    )

    title: str | None = Field(default=None, min_length=1, max_length=200)
    note: str | None = Field(default=None, max_length=5000)
    due_at: AwareDatetime | None = Field(default=None, description=_DUE_AT_DESC)
    date: Date | None = Field(default=None, description=_DATE_DESC)

    @model_validator(mode="after")
    def _at_most_one_time_field(self) -> Self:
        if self.due_at is not None and self.date is not None:
            raise ValueError(_ONE_OF_ERROR)
        return self


class ReminderOut(ORM):
    id: uuid.UUID
    title: str
    note: str | None
    due_at: datetime
    all_day: bool
    fire_at: datetime
    status: str
    attempts: int
    sent_at: datetime | None
    created_at: datetime
    updated_at: datetime


# --- Admin -----------------------------------------------------------------------


class AdminUserCreate(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: Literal["admin", "user"] = "user"
    timezone: str = "Asia/Ho_Chi_Minh"

    _tz = field_validator("timezone")(_check_timezone)


class AdminUserPatch(BaseModel):
    role: Literal["admin", "user"]


class ResetPasswordIn(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)


class TestNotificationIn(BaseModel):
    message: str = Field(default="🔔 Đây là thông báo thử từ Reminder App", max_length=1000)


class AdminUserListItem(ORM):
    id: uuid.UUID
    email: str
    role: str
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None
    deleted_at: datetime | None
    has_telegram: bool


class ReminderCounts(BaseModel):
    pending: int = 0
    queued: int = 0
    sent: int = 0
    failed: int = 0
    total: int = 0


class NotificationLogOut(ORM):
    id: uuid.UUID
    user_id: uuid.UUID
    reminder_id: uuid.UUID | None
    kind: str
    channel_type: str | None
    status: str
    error: str | None
    created_at: datetime


class AdminUserDetail(BaseModel):
    user: UserOut
    deleted_at: datetime | None
    channels: list[ChannelOut]
    reminder_counts: ReminderCounts  # chỉ số lượng, không lộ nội dung reminder
    recent_notifications: list[NotificationLogOut]


class AuditLogOut(ORM):
    id: uuid.UUID
    actor_id: uuid.UUID | None
    action: str
    target_user_id: uuid.UUID | None
    detail: dict | None
    created_at: datetime


class Page[T](BaseModel):
    items: list[T]
    total: int
    page: int
    size: int
