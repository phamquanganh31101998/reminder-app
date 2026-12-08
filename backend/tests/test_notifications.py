from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app import notifications, telegram
from app.db import get_sessionmaker
from app.models import (
    CHANNEL_TELEGRAM,
    NotificationChannel,
    NotificationLog,
    Reminder,
    TelegramLinkCode,
)

NOW = datetime(2030, 1, 15, 2, 0, tzinfo=UTC)


class FakeTelegram:
    def __init__(self, fail: bool = False):
        self.fail = fail
        self.messages: list[tuple[str, str]] = []

    def __call__(self, address: str, text: str) -> None:
        if self.fail:
            raise RuntimeError("telegram down")
        self.messages.append((address, text))


@pytest.fixture
def channel(db, alice):
    ch = NotificationChannel(
        user_id=alice.id, type=CHANNEL_TELEGRAM, address="chat-1", verified_at=NOW
    )
    db.add(ch)
    db.commit()
    return ch


def _reminder(db, user, fire_at, **kw) -> Reminder:
    r = Reminder(
        user_id=user.id,
        title=kw.pop("title", "Uống thuốc"),
        due_at=fire_at,
        fire_at=fire_at,
        **kw,
    )
    db.add(r)
    db.commit()
    return r


def test_claim_only_due_pending_reminders(db, alice):
    due = _reminder(db, alice, NOW - timedelta(seconds=1))
    future = _reminder(db, alice, NOW + timedelta(minutes=5))
    sent = _reminder(db, alice, NOW - timedelta(hours=1), status="sent")

    ids = notifications.claim_due_reminders(db, now=NOW)
    assert ids == [due.id]

    db.expire_all()
    assert db.get(Reminder, due.id).status == "queued"
    assert db.get(Reminder, future.id).status == "pending"
    assert db.get(Reminder, sent.id).status == "sent"

    # Quét lần 2 không lấy lại reminder đã queued.
    assert notifications.claim_due_reminders(db, now=NOW) == []


def test_claim_skips_rows_locked_by_another_process(db, alice):
    """Mô phỏng 2 Beat/worker chạy cùng lúc: dòng đang bị khoá thì bị bỏ qua, không chờ."""
    locked = _reminder(db, alice, NOW - timedelta(seconds=1), title="A")
    free = _reminder(db, alice, NOW - timedelta(seconds=1), title="B")

    with get_sessionmaker()() as other:
        other.scalar(select(Reminder).where(Reminder.id == locked.id).with_for_update())
        ids = notifications.claim_due_reminders(db, now=NOW)
        other.rollback()

    assert ids == [free.id]


def test_claim_recovers_stuck_queued_reminders(db, alice):
    stuck = _reminder(
        db, alice, NOW - timedelta(hours=1), status="queued", queued_at=NOW - timedelta(minutes=30)
    )
    recent = _reminder(
        db, alice, NOW - timedelta(hours=1), status="queued", queued_at=NOW - timedelta(minutes=1)
    )
    assert notifications.claim_due_reminders(db, now=NOW) == [stuck.id]
    assert recent.id  # vẫn đang được xử lý, chưa nhặt lại


def test_deliver_sends_once(db, alice, channel):
    reminder = _reminder(db, alice, NOW, status="queued", note="sau bữa sáng")
    fake = FakeTelegram()

    assert (
        notifications.deliver_reminder(db, reminder.id, {CHANNEL_TELEGRAM: fake}, now=NOW) == "sent"
    )
    # Task bị giao lại lần 2 (vd worker restart) → không gửi trùng.
    assert (
        notifications.deliver_reminder(db, reminder.id, {CHANNEL_TELEGRAM: fake}, now=NOW)
        == "skipped:sent"
    )

    assert len(fake.messages) == 1
    address, text = fake.messages[0]
    assert address == "chat-1"
    assert "Uống thuốc" in text and "sau bữa sáng" in text

    db.expire_all()
    assert db.get(Reminder, reminder.id).sent_at == NOW
    logs = db.scalars(select(NotificationLog)).all()
    assert [(log.kind, log.status) for log in logs] == [("reminder", "sent")]


def test_deliver_retries_then_fails(db, alice, channel):
    reminder = _reminder(db, alice, NOW, status="queued")
    broken = {CHANNEL_TELEGRAM: FakeTelegram(fail=True)}

    assert notifications.deliver_reminder(db, reminder.id, broken, now=NOW) == "retry"
    db.expire_all()
    r = db.get(Reminder, reminder.id)
    assert (r.status, r.attempts) == ("pending", 1)
    assert r.fire_at == NOW + timedelta(minutes=1)  # hẹn thử lại

    for expected in ("retry", "failed"):
        r.status = "queued"
        db.commit()
        assert notifications.deliver_reminder(db, reminder.id, broken, now=NOW) == expected
        db.expire_all()
        r = db.get(Reminder, reminder.id)

    assert (r.status, r.attempts) == ("failed", 3)


def test_deliver_skips_when_user_changed_time(db, alice, channel):
    # User sửa giờ trong lúc job đang nằm trong queue → status quay về pending.
    reminder = _reminder(db, alice, NOW, status="pending")
    fake = FakeTelegram()
    assert (
        notifications.deliver_reminder(db, reminder.id, {CHANNEL_TELEGRAM: fake}, now=NOW)
        == "skipped:pending"
    )
    assert fake.messages == []


def test_deliver_to_locked_user_fails(db, alice, channel):
    reminder = _reminder(db, alice, NOW, status="queued")
    alice.is_active = False
    db.commit()
    fake = FakeTelegram()
    assert (
        notifications.deliver_reminder(db, reminder.id, {CHANNEL_TELEGRAM: fake}, now=NOW)
        == "failed:user_inactive"
    )
    assert fake.messages == []


def test_test_notification_is_logged(db, alice, channel):
    fake = FakeTelegram()
    result = notifications.deliver_test(db, alice.id, "ping", {CHANNEL_TELEGRAM: fake})
    assert result.sent == 1
    assert fake.messages == [("chat-1", "ping")]
    log = db.scalars(select(NotificationLog)).one()
    assert (log.kind, log.status, log.reminder_id) == ("test", "sent", None)


# --- Liên kết Telegram -------------------------------------------------------------


def test_telegram_link_flow(client, alice_auth, db, alice):
    r = client.post("/me/telegram/link", headers=alice_auth)
    assert r.status_code == 200
    code = r.json()["code"]
    assert r.json()["url"] == f"https://t.me/test_reminder_bot?start={code}"

    result, user_id = telegram.link_chat(db, code, "987654")
    assert (result, user_id) == (telegram.LinkResult.LINKED, alice.id)

    channels = client.get("/me/channels", headers=alice_auth).json()
    assert [(c["type"], c["verified_at"] is not None) for c in channels] == [("telegram", True)]

    # Mã chỉ dùng được 1 lần.
    assert telegram.link_chat(db, code, "987654")[0] == telegram.LinkResult.INVALID


def test_telegram_link_code_expires(db, alice):
    db.add(
        TelegramLinkCode(
            code="old", user_id=alice.id, expires_at=datetime.now(UTC) - timedelta(seconds=1)
        )
    )
    db.commit()
    assert telegram.link_chat(db, "old", "1")[0] == telegram.LinkResult.INVALID
    assert telegram.link_chat(db, "does-not-exist", "1")[0] == telegram.LinkResult.INVALID


def test_httpx_request_logs_are_silenced_to_protect_bot_token():
    # httpx log URL ở mức INFO, mà URL Telegram chứa bot token.
    import logging

    import app.telegram  # noqa: F401  (import để chạy phần cấu hình logger)

    assert logging.getLogger("httpx").getEffectiveLevel() >= logging.WARNING
