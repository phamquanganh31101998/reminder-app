import base64
import json
import os
from datetime import UTC, datetime

import http_ece
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from sqlalchemy import select

from app import notifications, webpush
from app.config import Settings, get_settings
from app.models import CHANNEL_WEBPUSH, NotificationChannel, NotificationLog

APPLE = "https://web.push.apple.com/QGv1abc"
FCM = "https://fcm.googleapis.com/fcm/send/xyz"


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def browser_keys() -> tuple[ec.EllipticCurvePrivateKey, str, bytes, str]:
    """Giả lập phần trình duyệt tạo ra khi subscribe: cặp khoá p256dh + auth secret."""
    key = ec.generate_private_key(ec.SECP256R1())
    p256dh = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    auth = os.urandom(16)
    return key, b64(p256dh), auth, b64(auth)


def sub_body(endpoint: str = APPLE) -> dict:
    _, p256dh, _, auth = browser_keys()
    return {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}


@pytest.fixture
def vapid(monkeypatch):
    public_key, private_key = webpush.generate_vapid_keys()
    settings = get_settings()
    monkeypatch.setattr(settings, "vapid_public_key", public_key)
    monkeypatch.setattr(settings, "vapid_private_key", private_key)
    return public_key


class FakeResponse:
    def __init__(self, status_code: int):
        self.status_code = status_code
        self.reason = "fake"
        self.text = ""
        self.headers = {}


def fake_push_service(monkeypatch, status_code: int = 201) -> list[dict]:
    """Thay requests.post trong pywebpush: ghi lại request thay vì gọi Apple/Google thật."""
    calls: list[dict] = []

    def post(url, **kwargs):
        calls.append({"url": url, **kwargs})
        return FakeResponse(status_code)

    monkeypatch.setattr("pywebpush.requests.post", post)
    return calls


# --- API -------------------------------------------------------------------------


def test_config_requires_vapid_keys(client, alice_auth, monkeypatch):
    monkeypatch.setattr(get_settings(), "vapid_public_key", None)
    assert client.get("/me/webpush/config", headers=alice_auth).status_code == 503


def test_config_returns_public_key(client, alice_auth, vapid):
    r = client.get("/me/webpush/config", headers=alice_auth)
    assert r.status_code == 200
    assert r.json() == {"public_key": vapid}


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://web.push.apple.com/x",  # không phải https
        "https://postgres:5432/x",  # địa chỉ nội bộ (SSRF)
        "https://evil.com/web.push.apple.com",
        "https://web.push.apple.com.evil.com/x",
    ],
)
def test_subscribe_rejects_unknown_endpoints(client, alice_auth, endpoint):
    r = client.post("/me/webpush/subscriptions", json=sub_body(endpoint), headers=alice_auth)
    assert r.status_code == 422


def test_subscribe_stores_verified_channel(client, alice_auth, alice, db):
    r = client.post("/me/webpush/subscriptions", json=sub_body(), headers=alice_auth)
    assert r.status_code == 201
    assert r.json()["type"] == "webpush"
    assert r.json()["verified_at"] is not None

    channel = db.scalar(select(NotificationChannel))
    assert channel.user_id == alice.id
    assert webpush.endpoint_of(channel.address) == APPLE


def test_resubscribe_same_device_replaces_old_subscription(client, alice_auth, db):
    client.post("/me/webpush/subscriptions", json=sub_body(), headers=alice_auth)
    client.post("/me/webpush/subscriptions", json=sub_body(), headers=alice_auth)  # keys mới
    assert len(db.scalars(select(NotificationChannel)).all()) == 1


def test_device_switching_account_moves_subscription(client, alice_auth, bob_auth, bob, db):
    client.post("/me/webpush/subscriptions", json=sub_body(), headers=alice_auth)
    client.post("/me/webpush/subscriptions", json=sub_body(), headers=bob_auth)
    channels = db.scalars(select(NotificationChannel)).all()
    # Một điện thoại không được nhận reminder của cả 2 tài khoản.
    assert [c.user_id for c in channels] == [bob.id]


def test_unsubscribe_only_removes_own_subscription(client, alice_auth, bob_auth, db):
    client.post("/me/webpush/subscriptions", json=sub_body(APPLE), headers=alice_auth)
    client.post("/me/webpush/subscriptions", json=sub_body(FCM), headers=bob_auth)

    # Bob thử huỷ endpoint của Alice: không có tác dụng.
    r = client.request(
        "DELETE", "/me/webpush/subscriptions", json={"endpoint": APPLE}, headers=bob_auth
    )
    assert r.status_code == 204
    assert len(db.scalars(select(NotificationChannel)).all()) == 2

    client.request(
        "DELETE", "/me/webpush/subscriptions", json={"endpoint": APPLE}, headers=alice_auth
    )
    remaining = db.scalars(select(NotificationChannel)).all()
    assert [webpush.endpoint_of(c.address) for c in remaining] == [FCM]


def test_user_test_notification(client, alice_auth, alice, monkeypatch):
    from app.worker import tasks

    sent = []
    monkeypatch.setattr(tasks.send_test_notification, "delay", lambda *a: sent.append(a))

    assert client.post("/me/test-notification", json={}, headers=alice_auth).status_code == 409
    client.post("/me/webpush/subscriptions", json=sub_body(), headers=alice_auth)
    r = client.post("/me/test-notification", json={"message": "hi"}, headers=alice_auth)
    assert r.status_code == 202
    assert sent == [(str(alice.id), "hi")]


# --- Gửi ---------------------------------------------------------------------------


def test_send_encrypts_payload_and_signs_with_vapid(vapid, monkeypatch):
    calls = fake_push_service(monkeypatch)
    key, p256dh, auth, auth_b64 = browser_keys()
    address = webpush.subscription_address(APPLE, p256dh, auth_b64)

    webpush.send(address, "⏰ Họp nhóm\n🗓 09:00 10/12/2026")

    [call] = calls
    assert call["url"] == APPLE
    assert call["headers"]["content-encoding"] == "aes128gcm"
    assert call["headers"]["Authorization"].startswith("vapid t=")
    # Giải mã như trình duyệt sẽ làm: chỉ thiết bị giữ khoá riêng mới đọc được nội dung.
    plain = http_ece.decrypt(call["data"], private_key=key, auth_secret=auth, version="aes128gcm")
    assert json.loads(plain) == {"title": "⏰ Họp nhóm", "body": "🗓 09:00 10/12/2026", "url": "/"}


def test_send_without_vapid_keys_fails_clearly(monkeypatch):
    monkeypatch.setattr(get_settings(), "vapid_private_key", None)
    _, p256dh, _, auth = browser_keys()
    with pytest.raises(webpush.WebPushNotConfigured):
        webpush.send(webpush.subscription_address(APPLE, p256dh, auth), "x")


@pytest.mark.parametrize("status_code", [404, 410])
def test_expired_subscription_is_reported_as_gone(vapid, monkeypatch, status_code):
    fake_push_service(monkeypatch, status_code)
    _, p256dh, _, auth = browser_keys()
    with pytest.raises(webpush.SubscriptionGone):
        webpush.send(webpush.subscription_address(APPLE, p256dh, auth), "x")


def test_other_push_errors_are_retried_not_removed(vapid, monkeypatch):
    fake_push_service(monkeypatch, 500)
    _, p256dh, _, auth = browser_keys()
    with pytest.raises(RuntimeError, match="HTTP 500"):
        webpush.send(webpush.subscription_address(APPLE, p256dh, auth), "x")


def test_gone_subscription_is_deleted_and_logged(db, alice):
    _, p256dh, _, auth = browser_keys()
    db.add(
        NotificationChannel(
            user_id=alice.id,
            type=CHANNEL_WEBPUSH,
            address=webpush.subscription_address(APPLE, p256dh, auth),
            verified_at=datetime.now(UTC),
        )
    )
    db.commit()

    def gone(address, text):
        raise webpush.SubscriptionGone("subscription expired (HTTP 410)")

    result = notifications.deliver_test(db, alice.id, "hi", {CHANNEL_WEBPUSH: gone})

    assert result.failed == 1
    assert db.scalars(select(NotificationChannel)).all() == []
    log = db.scalar(select(NotificationLog))
    assert log.status == "failed"
    assert "channel removed" in log.error


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("ops@example.org", "mailto:ops@example.org"),
        ("mailto:ops@example.org", "mailto:ops@example.org"),
        ("https://example.org", "https://example.org"),
    ],
)
def test_vapid_subject_accepts_bare_email(monkeypatch, value: str, expected: str) -> None:
    monkeypatch.setenv("VAPID_SUBJECT", value)
    assert Settings().vapid_subject == expected


def test_vapid_subject_rejects_garbage(monkeypatch) -> None:
    monkeypatch.setenv("VAPID_SUBJECT", "admin")
    with pytest.raises(ValueError, match="VAPID_SUBJECT"):
        Settings()
