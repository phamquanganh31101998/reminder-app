"""Cấu hình nhắc việc: mặc định toàn hệ thống + ghi đè theo từng user.

Cấu hình hiệu lực của một user = DEFAULTS  <  default_settings (DB)  <  user_settings (DB).

Từ cấu hình hiệu lực ta tính `fire_at` (thời điểm thực sự gửi noti) cho mỗi reminder.
Mỗi khi cấu hình thay đổi, `fire_at` của các reminder đang chờ được tính lại.
"""

import uuid
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import REMINDER_PENDING, DefaultSetting, Reminder, User, UserSetting


def _parse_hhmm(value: str) -> time:
    try:
        hour, minute = value.split(":")
        return time(int(hour), int(minute))
    except ValueError as exc:
        raise ValueError("phải có dạng HH:MM, vd 08:00") from exc


class QuietHours(BaseModel):
    enabled: bool = False
    start: str = "22:00"
    end: str = "07:00"

    @field_validator("start", "end")
    @classmethod
    def _check_time(cls, value: str) -> str:
        _parse_hhmm(value)
        return value


class EffectiveSettings(BaseModel):
    """Cấu hình đầy đủ (đã gộp). Mọi trường đều có giá trị."""

    all_day_time: str = "08:00"  # giờ nhắc cho reminder "cả ngày"
    lead_minutes: int = Field(default=0, ge=0, le=7 * 24 * 60)  # nhắc trước X phút
    quiet_hours: QuietHours = QuietHours()
    max_reminders: int = Field(default=100, ge=1, le=10_000)  # số reminder đang chờ tối đa

    @field_validator("all_day_time")
    @classmethod
    def _check_time(cls, value: str) -> str:
        _parse_hhmm(value)
        return value


class SettingsPatch(BaseModel):
    """Dùng cho PATCH/PUT: trường nào gửi lên thì cập nhật; gửi `null` để bỏ ghi đè."""

    all_day_time: str | None = None
    lead_minutes: int | None = Field(default=None, ge=0, le=7 * 24 * 60)
    quiet_hours: QuietHours | None = None
    max_reminders: int | None = Field(default=None, ge=1, le=10_000)

    @field_validator("all_day_time")
    @classmethod
    def _check_time(cls, value: str | None) -> str | None:
        if value is not None:
            _parse_hhmm(value)
        return value

    @model_validator(mode="after")
    def _not_empty(self) -> "SettingsPatch":
        if not self.model_fields_set:
            raise ValueError("cần ít nhất một trường cấu hình")
        return self


SETTING_KEYS = tuple(EffectiveSettings.model_fields)


def get_default_overrides(db: Session) -> dict[str, Any]:
    rows = db.scalars(select(DefaultSetting)).all()
    return {row.key: row.value for row in rows if row.key in SETTING_KEYS}


def get_user_overrides(db: Session, user_id: uuid.UUID) -> dict[str, Any]:
    rows = db.scalars(select(UserSetting).where(UserSetting.user_id == user_id)).all()
    return {row.key: row.value for row in rows if row.key in SETTING_KEYS}


def get_defaults(db: Session) -> EffectiveSettings:
    return EffectiveSettings(**get_default_overrides(db))


def get_effective(db: Session, user_id: uuid.UUID) -> EffectiveSettings:
    merged = {**get_default_overrides(db), **get_user_overrides(db, user_id)}
    return EffectiveSettings(**merged)


def _jsonable(patch: SettingsPatch) -> dict[str, Any]:
    return {k: v for k, v in patch.model_dump(mode="json").items() if k in patch.model_fields_set}


def apply_default_patch(db: Session, patch: SettingsPatch) -> dict[str, Any]:
    """Cập nhật cấu hình mặc định. Trả về các thay đổi (để ghi audit log)."""
    changes = _jsonable(patch)
    for key, value in changes.items():
        row = db.get(DefaultSetting, key)
        if value is None:
            if row:
                db.delete(row)
        elif row:
            row.value = value
        else:
            db.add(DefaultSetting(key=key, value=value))
    db.flush()
    return changes


def apply_user_patch(db: Session, user_id: uuid.UUID, patch: SettingsPatch) -> dict[str, Any]:
    changes = _jsonable(patch)
    for key, value in changes.items():
        row = db.get(UserSetting, (user_id, key))
        if value is None:
            if row:
                db.delete(row)
        elif row:
            row.value = value
        else:
            db.add(UserSetting(user_id=user_id, key=key, value=value))
    db.flush()
    return changes


# --- Tính thời điểm gửi ---------------------------------------------------------


def due_at_for_all_day(day: date, tz_name: str) -> datetime:
    """Reminder cả ngày: lưu due_at là 00:00 ngày đó theo múi giờ của user."""
    return datetime.combine(day, time(0, 0), tzinfo=ZoneInfo(tz_name))


def _in_quiet_hours(local: datetime, quiet: QuietHours) -> bool:
    start, end = _parse_hhmm(quiet.start), _parse_hhmm(quiet.end)
    now = local.time()
    if start == end:
        return False
    if start < end:  # vd 13:00–15:00
        return start <= now < end
    return now >= start or now < end  # qua nửa đêm, vd 22:00–07:00


def _end_of_quiet_hours(local: datetime, quiet: QuietHours) -> datetime:
    end = _parse_hhmm(quiet.end)
    candidate = local.replace(hour=end.hour, minute=end.minute, second=0, microsecond=0)
    if candidate <= local:
        candidate += timedelta(days=1)
    return candidate


def compute_fire_at(
    due_at: datetime, all_day: bool, tz_name: str, settings: EffectiveSettings
) -> datetime:
    """Thời điểm gửi noti cho một reminder.

    1. Reminder cả ngày: nhắc vào `all_day_time` của ngày đó (theo múi giờ user).
    2. Trừ đi `lead_minutes` (nhắc trước).
    3. Nếu rơi vào giờ yên lặng: dời tới lúc hết giờ yên lặng.
    """
    tz = ZoneInfo(tz_name)
    local = due_at.astimezone(tz)
    if all_day:
        at = _parse_hhmm(settings.all_day_time)
        local = local.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)

    local = local - timedelta(minutes=settings.lead_minutes)

    if settings.quiet_hours.enabled and _in_quiet_hours(local, settings.quiet_hours):
        local = _end_of_quiet_hours(local, settings.quiet_hours)

    return local.astimezone(ZoneInfo("UTC"))


def recompute_fire_times(db: Session, user_ids: list[uuid.UUID] | None = None) -> int:
    """Tính lại fire_at cho các reminder đang chờ (sau khi cấu hình thay đổi).

    user_ids=None nghĩa là mọi user (khi đổi cấu hình mặc định).
    """
    # attempts > 0: reminder đang chờ thử gửi lại (fire_at là lịch retry) → không đụng tới.
    query = (
        select(Reminder, User)
        .join(User, User.id == Reminder.user_id)
        .where(Reminder.status == REMINDER_PENDING, Reminder.attempts == 0)
    )
    if user_ids is not None:
        query = query.where(Reminder.user_id.in_(user_ids))

    cache: dict[uuid.UUID, EffectiveSettings] = {}
    count = 0
    for reminder, user in db.execute(query).all():
        if user.id not in cache:
            cache[user.id] = get_effective(db, user.id)
        reminder.fire_at = compute_fire_at(
            reminder.due_at, reminder.all_day, user.timezone, cache[user.id]
        )
        count += 1
    db.flush()
    return count
