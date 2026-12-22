import secrets
import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import exists, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Session

from app import user_settings, webpush
from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.models import (
    CHANNEL_WEBPUSH,
    REMINDER_PENDING,
    REMINDER_QUEUED,
    NotificationChannel,
    Reminder,
    TelegramLinkCode,
    User,
)
from app.schemas import (
    ChannelOut,
    MePatch,
    Page,
    ReminderCreate,
    ReminderOut,
    ReminderUpdate,
    SettingsOut,
    TelegramLinkOut,
    TestNotificationIn,
    UserOut,
    WebPushConfigOut,
    WebPushSubscriptionIn,
    WebPushUnsubscribeIn,
)

router = APIRouter(prefix="/me", tags=["me"])


@router.get("", response_model=UserOut)
def get_me(user: User = Depends(get_current_user)) -> User:
    return user


@router.patch("", response_model=UserOut)
def patch_me(
    body: MePatch, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> User:
    if body.timezone is not None and body.timezone != user.timezone:
        user.timezone = body.timezone
        db.flush()
        user_settings.recompute_fire_times(db, [user.id])
    db.commit()
    return user


# --- Cấu hình cá nhân ------------------------------------------------------------


def build_settings_out(db: Session, user_id: uuid.UUID) -> SettingsOut:
    return SettingsOut(
        effective=user_settings.get_effective(db, user_id),
        overrides=user_settings.get_user_overrides(db, user_id),
        defaults=user_settings.get_defaults(db),
    )


@router.get("/settings", response_model=SettingsOut)
def get_my_settings(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> SettingsOut:
    return build_settings_out(db, user.id)


@router.patch("/settings", response_model=SettingsOut)
def patch_my_settings(
    body: user_settings.SettingsPatch,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SettingsOut:
    # Giới hạn số reminder là để bảo vệ hệ thống: chỉ admin được đổi, user không tự nâng được.
    if "max_reminders" in body.model_fields_set:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "max_reminders can only be changed by admin")
    user_settings.apply_user_patch(db, user.id, body)
    user_settings.recompute_fire_times(db, [user.id])
    db.commit()
    return build_settings_out(db, user.id)


# --- Kênh thông báo / Telegram ---------------------------------------------------


@router.get("/channels", response_model=list[ChannelOut])
def list_my_channels(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[NotificationChannel]:
    return list(
        db.scalars(select(NotificationChannel).where(NotificationChannel.user_id == user.id))
    )


@router.delete("/channels/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_channel(
    channel_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    channel = db.get(NotificationChannel, channel_id)
    if channel is None or channel.user_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Channel not found")
    db.delete(channel)
    db.commit()


@router.post("/telegram/link", response_model=TelegramLinkOut)
def create_telegram_link(
    user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> TelegramLinkOut:
    """Tạo mã dùng 1 lần. User mở link, bấm Start trong Telegram là xong."""
    settings = get_settings()
    code = secrets.token_urlsafe(16)
    expires_at = datetime.now(UTC) + timedelta(minutes=settings.telegram_link_code_minutes)
    db.add(TelegramLinkCode(code=code, user_id=user.id, expires_at=expires_at))
    db.commit()
    url = (
        f"https://t.me/{settings.telegram_bot_username}?start={code}"
        if settings.telegram_bot_username
        else None
    )
    return TelegramLinkOut(code=code, url=url, expires_at=expires_at)


# --- Web Push (PWA) -------------------------------------------------------------


def _webpush_channels_with_endpoint(endpoint: str):
    # address là JSON dạng chuỗi → ép sang JSONB để so sánh đúng trường endpoint.
    return select(NotificationChannel).where(
        NotificationChannel.type == CHANNEL_WEBPUSH,
        NotificationChannel.address.cast(JSONB)["endpoint"].astext == endpoint,
    )


@router.get("/webpush/config", response_model=WebPushConfigOut)
def get_webpush_config(_: User = Depends(get_current_user)) -> WebPushConfigOut:
    public_key = get_settings().vapid_public_key
    if not public_key:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Web Push is not configured")
    return WebPushConfigOut(public_key=public_key)


@router.post(
    "/webpush/subscriptions", response_model=ChannelOut, status_code=status.HTTP_201_CREATED
)
def subscribe_webpush(
    body: WebPushSubscriptionIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationChannel:
    """Lưu subscription của thiết bị này. Gọi lại nhiều lần vẫn an toàn."""
    if not webpush.is_allowed_endpoint(body.endpoint):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unsupported push endpoint")

    # Một thiết bị (endpoint) chỉ thuộc về 1 user: thiết bị đổi tài khoản, hoặc trình duyệt
    # cấp lại keys mới cho cùng endpoint → xoá bản cũ rồi lưu bản mới.
    for old in db.scalars(_webpush_channels_with_endpoint(body.endpoint)):
        db.delete(old)
    db.flush()

    channel = NotificationChannel(
        user_id=user.id,
        type=CHANNEL_WEBPUSH,
        address=webpush.subscription_address(body.endpoint, body.keys.p256dh, body.keys.auth),
        # Có subscription nghĩa là user đã cho phép thông báo trên thiết bị này.
        verified_at=datetime.now(UTC),
    )
    db.add(channel)
    db.commit()
    return channel


@router.delete("/webpush/subscriptions", status_code=status.HTTP_204_NO_CONTENT)
def unsubscribe_webpush(
    body: WebPushUnsubscribeIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    for channel in db.scalars(
        _webpush_channels_with_endpoint(body.endpoint).where(NotificationChannel.user_id == user.id)
    ):
        db.delete(channel)
    db.commit()


@router.post("/test-notification", status_code=status.HTTP_202_ACCEPTED)
def send_my_test_notification(
    body: TestNotificationIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """User tự gửi thông báo thử tới mọi kênh của mình (kiểm tra đã bật thông báo đúng chưa)."""
    has_channel = db.scalar(
        select(
            exists().where(
                NotificationChannel.user_id == user.id,
                NotificationChannel.verified_at.is_not(None),
            )
        )
    )
    if not has_channel:
        raise HTTPException(status.HTTP_409_CONFLICT, "No notification channel yet")

    from app.worker.tasks import send_test_notification as task

    task.delay(str(user.id), body.message)
    return {"queued": True}


# --- Reminders -------------------------------------------------------------------
# Mọi truy vấn đều lọc theo user.id lấy từ token: user A không bao giờ đọc/sửa
# được reminder của user B dù có đoán được id (chống lỗi IDOR).


def _get_own_reminder(db: Session, user: User, reminder_id: uuid.UUID) -> Reminder:
    reminder = db.scalar(
        select(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user.id)
    )
    if reminder is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Reminder not found")
    return reminder


@router.get("/reminders", response_model=Page[ReminderOut])
def list_reminders(
    status_filter: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Page[ReminderOut]:
    query = select(Reminder).where(Reminder.user_id == user.id)
    if status_filter:
        query = query.where(Reminder.status == status_filter)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(query.order_by(Reminder.due_at).offset((page - 1) * size).limit(size)).all()
    return Page[ReminderOut](
        items=[ReminderOut.model_validate(r) for r in items], total=total, page=page, size=size
    )


@router.post("/reminders", response_model=ReminderOut, status_code=status.HTTP_201_CREATED)
def create_reminder(
    body: ReminderCreate, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Reminder:
    settings = user_settings.get_effective(db, user.id)
    active = db.scalar(
        select(func.count())
        .select_from(Reminder)
        .where(
            Reminder.user_id == user.id,
            Reminder.status.in_([REMINDER_PENDING, REMINDER_QUEUED]),
        )
    )
    if active >= settings.max_reminders:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"Reminder limit reached ({settings.max_reminders} pending reminders)",
        )

    if body.date is not None:
        due_at, all_day = user_settings.due_at_for_all_day(body.date, user.timezone), True
    else:
        due_at, all_day = body.due_at, False

    reminder = Reminder(
        user_id=user.id,
        title=body.title,
        note=body.note,
        due_at=due_at,
        all_day=all_day,
        fire_at=user_settings.compute_fire_at(due_at, all_day, user.timezone, settings),
        status=REMINDER_PENDING,
    )
    db.add(reminder)
    db.commit()
    return reminder


@router.get("/reminders/{reminder_id}", response_model=ReminderOut)
def get_reminder(
    reminder_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Reminder:
    return _get_own_reminder(db, user, reminder_id)


@router.patch("/reminders/{reminder_id}", response_model=ReminderOut)
def update_reminder(
    reminder_id: uuid.UUID,
    body: ReminderUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Reminder:
    reminder = _get_own_reminder(db, user, reminder_id)
    fields = body.model_fields_set

    if "title" in fields and body.title is not None:
        reminder.title = body.title
    if "note" in fields:
        reminder.note = body.note

    time_changed = False
    if body.date is not None:
        reminder.due_at = user_settings.due_at_for_all_day(body.date, user.timezone)
        reminder.all_day = True
        time_changed = True
    elif body.due_at is not None:
        reminder.due_at = body.due_at
        reminder.all_day = False
        time_changed = True

    if time_changed:
        settings = user_settings.get_effective(db, user.id)
        reminder.fire_at = user_settings.compute_fire_at(
            reminder.due_at, reminder.all_day, user.timezone, settings
        )
        # Đổi giờ thì nhắc lại từ đầu, kể cả khi đã gửi hoặc đang nằm trong queue
        # (worker chỉ gửi reminder có status "queued", nên job cũ trong queue sẽ bị bỏ qua).
        reminder.status = REMINDER_PENDING
        reminder.attempts = 0
        reminder.queued_at = None
        reminder.sent_at = None

    db.commit()
    return reminder


@router.delete("/reminders/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(
    reminder_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> None:
    db.delete(_get_own_reminder(db, user, reminder_id))
    db.commit()
