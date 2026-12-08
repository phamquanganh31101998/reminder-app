import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app import audit, user_settings
from app.api.auth import revoke_all_refresh_tokens
from app.api.me import build_settings_out
from app.db import get_db
from app.deps import require_admin
from app.models import (
    CHANNEL_TELEGRAM,
    ROLE_ADMIN,
    AuditLog,
    NotificationChannel,
    NotificationLog,
    Reminder,
    User,
)
from app.schemas import (
    AdminUserCreate,
    AdminUserDetail,
    AdminUserListItem,
    AdminUserPatch,
    AuditLogOut,
    ChannelOut,
    NotificationLogOut,
    Page,
    ReminderCounts,
    ResetPasswordIn,
    SettingsOut,
    TestNotificationIn,
    UserOut,
)
from app.security import hash_password

router = APIRouter(prefix="/admin", tags=["admin"])


# --- Helpers ---------------------------------------------------------------------


def _get_user(db: Session, user_id: uuid.UUID, *, include_deleted: bool = False) -> User:
    user = db.get(User, user_id)
    if user is None or (user.deleted_at is not None and not include_deleted):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return user


def _guard_not_self(admin: User, target: User, action: str) -> None:
    if admin.id == target.id:
        raise HTTPException(status.HTTP_409_CONFLICT, f"You cannot {action} your own account")


def _guard_not_last_admin(db: Session, target: User) -> None:
    """Không cho khoá/xoá/hạ quyền admin cuối cùng: hệ thống sẽ không còn ai quản trị."""
    if target.role != ROLE_ADMIN:
        return
    others = db.scalar(
        select(func.count())
        .select_from(User)
        .where(
            User.role == ROLE_ADMIN,
            User.is_active.is_(True),
            User.deleted_at.is_(None),
            User.id != target.id,
        )
    )
    if not others:
        raise HTTPException(status.HTTP_409_CONFLICT, "Cannot remove the last active admin")


def _has_telegram():
    return exists().where(
        NotificationChannel.user_id == User.id,
        NotificationChannel.type == CHANNEL_TELEGRAM,
        NotificationChannel.verified_at.is_not(None),
    )


# --- Users -----------------------------------------------------------------------


@router.get("/users", response_model=Page[AdminUserListItem])
def list_users(
    q: str | None = Query(default=None, description="Tìm theo email"),
    role: Literal["admin", "user"] | None = None,
    status_filter: Literal["active", "locked", "deleted"] | None = Query(
        default=None, alias="status"
    ),
    telegram: bool | None = Query(default=None, description="Đã kết nối Telegram chưa"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Page[AdminUserListItem]:
    has_telegram = _has_telegram().label("has_telegram")
    query = select(User, has_telegram)

    if status_filter == "deleted":
        query = query.where(User.deleted_at.is_not(None))
    else:
        query = query.where(User.deleted_at.is_(None))
        if status_filter == "active":
            query = query.where(User.is_active.is_(True))
        elif status_filter == "locked":
            query = query.where(User.is_active.is_(False))
    if q:
        query = query.where(User.email.ilike(f"%{q.lower()}%"))
    if role:
        query = query.where(User.role == role)
    if telegram is not None:
        query = query.where(_has_telegram() if telegram else ~_has_telegram())

    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = db.execute(
        query.order_by(User.created_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    items = [
        AdminUserListItem(
            id=u.id,
            email=u.email,
            role=u.role,
            is_active=u.is_active,
            created_at=u.created_at,
            last_login_at=u.last_login_at,
            deleted_at=u.deleted_at,
            has_telegram=flag,
        )
        for u, flag in rows
    ]
    return Page[AdminUserListItem](items=items, total=total, page=page, size=size)


@router.post("/users", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    body: AdminUserCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> User:
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        role=body.role,
        timezone=body.timezone,
    )
    db.add(user)
    db.flush()
    audit.record(db, admin.id, "user.create", user.id, {"email": email, "role": body.role})
    db.commit()
    return user


@router.get("/users/{user_id}", response_model=AdminUserDetail)
def get_user_detail(
    user_id: uuid.UUID, _: User = Depends(require_admin), db: Session = Depends(get_db)
) -> AdminUserDetail:
    user = _get_user(db, user_id, include_deleted=True)

    # Chỉ đếm số lượng theo trạng thái: admin không xem được nội dung reminder.
    counts = ReminderCounts()
    for status_name, count in db.execute(
        select(Reminder.status, func.count())
        .where(Reminder.user_id == user.id)
        .group_by(Reminder.status)
    ):
        setattr(counts, status_name, count)
        counts.total += count

    channels = db.scalars(
        select(NotificationChannel).where(NotificationChannel.user_id == user.id)
    ).all()
    logs = db.scalars(
        select(NotificationLog)
        .where(NotificationLog.user_id == user.id)
        .order_by(NotificationLog.created_at.desc())
        .limit(10)
    ).all()
    return AdminUserDetail(
        user=UserOut.model_validate(user),
        deleted_at=user.deleted_at,
        channels=[ChannelOut.model_validate(c) for c in channels],
        reminder_counts=counts,
        recent_notifications=[NotificationLogOut.model_validate(log) for log in logs],
    )


@router.patch("/users/{user_id}", response_model=UserOut)
def change_role(
    user_id: uuid.UUID,
    body: AdminUserPatch,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> User:
    user = _get_user(db, user_id)
    if body.role != user.role:
        _guard_not_self(admin, user, "change the role of")
        if body.role != ROLE_ADMIN:
            _guard_not_last_admin(db, user)
        audit.record(db, admin.id, "user.role", user.id, {"from": user.role, "to": body.role})
        user.role = body.role
        db.commit()
    return user


@router.post("/users/{user_id}/lock", response_model=UserOut)
def lock_user(
    user_id: uuid.UUID, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> User:
    user = _get_user(db, user_id)
    if user.is_active:
        _guard_not_self(admin, user, "lock")
        _guard_not_last_admin(db, user)
        user.is_active = False
        revoke_all_refresh_tokens(db, user.id)
        audit.record(db, admin.id, "user.lock", user.id)
        db.commit()
    return user


@router.post("/users/{user_id}/unlock", response_model=UserOut)
def unlock_user(
    user_id: uuid.UUID, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> User:
    user = _get_user(db, user_id)
    if not user.is_active:
        user.is_active = True
        audit.record(db, admin.id, "user.unlock", user.id)
        db.commit()
    return user


@router.post("/users/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    user_id: uuid.UUID,
    body: ResetPasswordIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    user = _get_user(db, user_id)
    user.password_hash = hash_password(body.new_password)
    revoke_all_refresh_tokens(db, user.id)  # đăng xuất khỏi mọi thiết bị
    audit.record(db, admin.id, "user.reset_password", user.id)  # KHÔNG ghi mật khẩu vào log
    db.commit()


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: uuid.UUID, admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> None:
    """Xoá mềm: giữ lại dòng user để log và audit log vẫn tham chiếu được."""
    user = _get_user(db, user_id)
    _guard_not_self(admin, user, "delete")
    _guard_not_last_admin(db, user)
    user.deleted_at = datetime.now(UTC)
    user.is_active = False
    revoke_all_refresh_tokens(db, user.id)
    audit.record(db, admin.id, "user.delete", user.id, {"email": user.email})
    db.commit()


# --- Cấu hình --------------------------------------------------------------------


@router.get("/settings", response_model=user_settings.EffectiveSettings)
def get_default_settings(
    _: User = Depends(require_admin), db: Session = Depends(get_db)
) -> user_settings.EffectiveSettings:
    return user_settings.get_defaults(db)


@router.patch("/settings", response_model=user_settings.EffectiveSettings)
def patch_default_settings(
    body: user_settings.SettingsPatch,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> user_settings.EffectiveSettings:
    changes = user_settings.apply_default_patch(db, body)
    recomputed = user_settings.recompute_fire_times(db)  # áp dụng cho mọi user
    audit.record(
        db,
        admin.id,
        "settings.default.update",
        None,
        {"changes": changes, "recomputed": recomputed},
    )
    db.commit()
    return user_settings.get_defaults(db)


@router.get("/users/{user_id}/settings", response_model=SettingsOut)
def get_user_settings(
    user_id: uuid.UUID, _: User = Depends(require_admin), db: Session = Depends(get_db)
) -> SettingsOut:
    _get_user(db, user_id)
    return build_settings_out(db, user_id)


@router.patch("/users/{user_id}/settings", response_model=SettingsOut)
def patch_user_settings(
    user_id: uuid.UUID,
    body: user_settings.SettingsPatch,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> SettingsOut:
    _get_user(db, user_id)
    changes = user_settings.apply_user_patch(db, user_id, body)
    user_settings.recompute_fire_times(db, [user_id])
    audit.record(db, admin.id, "settings.user.update", user_id, {"changes": changes})
    db.commit()
    return build_settings_out(db, user_id)


# --- Thông báo thử ---------------------------------------------------------------


@router.post("/users/{user_id}/test-notification", status_code=status.HTTP_202_ACCEPTED)
def send_test_notification(
    user_id: uuid.UUID,
    body: TestNotificationIn,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict:
    """Đẩy việc gửi vào queue (worker gửi). Kết quả xem ở notification logs."""
    user = _get_user(db, user_id)
    has_channel = db.scalar(
        select(
            exists().where(
                NotificationChannel.user_id == user.id,
                NotificationChannel.verified_at.is_not(None),
            )
        )
    )
    if not has_channel:
        raise HTTPException(status.HTTP_409_CONFLICT, "User has no verified notification channel")

    from app.worker.tasks import send_test_notification as task

    audit.record(db, admin.id, "notification.test", user.id)
    db.commit()
    task.delay(str(user.id), body.message)
    return {"queued": True}


# --- Logs ------------------------------------------------------------------------


@router.get("/notification-logs", response_model=Page[NotificationLogOut])
def list_notification_logs(
    user_id: uuid.UUID | None = None,
    kind: Literal["reminder", "test"] | None = None,
    status_filter: Literal["sent", "failed"] | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Page[NotificationLogOut]:
    query = select(NotificationLog)
    if user_id:
        query = query.where(NotificationLog.user_id == user_id)
    if kind:
        query = query.where(NotificationLog.kind == kind)
    if status_filter:
        query = query.where(NotificationLog.status == status_filter)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(NotificationLog.created_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    return Page[NotificationLogOut](
        items=[NotificationLogOut.model_validate(i) for i in items],
        total=total,
        page=page,
        size=size,
    )


@router.get("/audit-logs", response_model=Page[AuditLogOut])
def list_audit_logs(
    actor_id: uuid.UUID | None = None,
    target_user_id: uuid.UUID | None = None,
    action: str | None = None,
    page: int = Query(default=1, ge=1),
    size: int = Query(default=50, ge=1, le=200),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Page[AuditLogOut]:
    query = select(AuditLog)
    if actor_id:
        query = query.where(AuditLog.actor_id == actor_id)
    if target_user_id:
        query = query.where(AuditLog.target_user_id == target_user_id)
    if action:
        query = query.where(AuditLog.action == action)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = db.scalars(
        query.order_by(AuditLog.created_at.desc()).offset((page - 1) * size).limit(size)
    ).all()
    return Page[AuditLogOut](
        items=[AuditLogOut.model_validate(i) for i in items], total=total, page=page, size=size
    )
