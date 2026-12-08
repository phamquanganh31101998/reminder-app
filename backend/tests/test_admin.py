from datetime import UTC, datetime

from app.models import CHANNEL_TELEGRAM, AuditLog, NotificationChannel
from tests.conftest import PASSWORD, make_user


def test_admin_endpoints_require_admin(client, alice_auth):
    assert client.get("/admin/users", headers=alice_auth).status_code == 403
    assert client.get("/admin/settings", headers=alice_auth).status_code == 403


def test_list_and_filter_users(client, admin_auth, alice, bob, db):
    db.add(
        NotificationChannel(
            user_id=alice.id, type=CHANNEL_TELEGRAM, address="111", verified_at=datetime.now(UTC)
        )
    )
    db.commit()

    r = client.get("/admin/users", headers=admin_auth)
    assert r.status_code == 200
    assert r.json()["total"] == 3

    r = client.get("/admin/users", params={"q": "ALI"}, headers=admin_auth)
    assert [u["email"] for u in r.json()["items"]] == ["alice@example.com"]

    r = client.get("/admin/users", params={"telegram": "true"}, headers=admin_auth)
    assert [u["email"] for u in r.json()["items"]] == ["alice@example.com"]

    r = client.get("/admin/users", params={"role": "admin"}, headers=admin_auth)
    assert [u["email"] for u in r.json()["items"]] == ["admin@example.com"]


def test_user_detail_shows_only_counts(client, admin_auth, alice, alice_auth):
    client.post("/me/reminders", json={"title": "Bí mật", "date": "2030-01-15"}, headers=alice_auth)
    client.post(
        "/me/reminders", json={"title": "Riêng tư", "date": "2030-01-16"}, headers=alice_auth
    )

    r = client.get(f"/admin/users/{alice.id}", headers=admin_auth)
    assert r.status_code == 200
    assert r.json()["reminder_counts"]["pending"] == 2
    assert r.json()["reminder_counts"]["total"] == 2
    # Nội dung reminder không xuất hiện ở bất cứ đâu trong response.
    assert "Bí mật" not in r.text and "Riêng tư" not in r.text


def test_lock_takes_effect_immediately(client, admin_auth, alice, alice_auth):
    r = client.post(f"/admin/users/{alice.id}/lock", headers=admin_auth)
    assert r.status_code == 200
    assert r.json()["is_active"] is False

    # Access token cũ của Alice chưa hết hạn nhưng bị từ chối ngay.
    assert client.get("/me", headers=alice_auth).status_code == 403
    r = client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    assert r.status_code == 403

    client.post(f"/admin/users/{alice.id}/unlock", headers=admin_auth)
    assert client.get("/me", headers=alice_auth).status_code == 200


def test_admin_cannot_lock_or_delete_self(client, admin, admin_auth):
    assert client.post(f"/admin/users/{admin.id}/lock", headers=admin_auth).status_code == 409
    assert client.delete(f"/admin/users/{admin.id}", headers=admin_auth).status_code == 409
    assert (
        client.patch(
            f"/admin/users/{admin.id}", json={"role": "user"}, headers=admin_auth
        ).status_code
        == 409
    )


def test_admin_can_lock_another_admin(client, admin, admin_auth, db):
    other = make_user(db, "admin2@example.com", role="admin")
    assert client.post(f"/admin/users/{other.id}/lock", headers=admin_auth).status_code == 200


def test_last_admin_guard(db, admin, alice):
    """Lớp bảo vệ dự phòng: qua API thì chốt "không tự khoá mình" đã chặn trước,
    nhưng hàm này vẫn phải đúng nếu sau này có luồng khác (CLI, job tự động...)."""
    import pytest
    from fastapi import HTTPException

    from app.api.admin import _guard_not_last_admin

    with pytest.raises(HTTPException) as exc:
        _guard_not_last_admin(db, admin)  # admin duy nhất
    assert exc.value.status_code == 409

    _guard_not_last_admin(db, alice)  # user thường: không bị chặn
    make_user(db, "admin2@example.com", role="admin")
    _guard_not_last_admin(db, admin)  # đã có admin khác: không bị chặn


def test_soft_delete(client, admin_auth, alice, db):
    assert client.delete(f"/admin/users/{alice.id}", headers=admin_auth).status_code == 204
    db.refresh(alice)
    assert alice.deleted_at is not None
    assert client.get("/admin/users", headers=admin_auth).json()["total"] == 1
    deleted = client.get("/admin/users", params={"status": "deleted"}, headers=admin_auth).json()
    assert [u["email"] for u in deleted["items"]] == ["alice@example.com"]


def test_reset_password(client, admin_auth, alice):
    r = client.post(
        f"/admin/users/{alice.id}/reset-password",
        json={"new_password": "brand-new-pass"},
        headers=admin_auth,
    )
    assert r.status_code == 204
    old = client.post("/auth/login", json={"email": alice.email, "password": PASSWORD})
    assert old.status_code == 401
    new = client.post("/auth/login", json={"email": alice.email, "password": "brand-new-pass"})
    assert new.status_code == 200


def test_admin_actions_are_audited(client, admin, admin_auth, alice, db):
    client.post(f"/admin/users/{alice.id}/lock", headers=admin_auth)
    client.patch(f"/admin/users/{alice.id}/settings", json={"lead_minutes": 5}, headers=admin_auth)
    client.post(
        f"/admin/users/{alice.id}/reset-password",
        json={"new_password": "brand-new-pass"},
        headers=admin_auth,
    )

    r = client.get(
        "/admin/audit-logs", params={"target_user_id": str(alice.id)}, headers=admin_auth
    )
    actions = [item["action"] for item in r.json()["items"]]
    assert set(actions) == {"user.lock", "settings.user.update", "user.reset_password"}
    assert all(item["actor_id"] == str(admin.id) for item in r.json()["items"])
    # Mật khẩu không bao giờ bị ghi vào audit log.
    assert "brand-new-pass" not in r.text
    assert db.query(AuditLog).count() == 3


def test_test_notification(client, admin_auth, alice, db, monkeypatch):
    sent = []
    from app.worker import tasks

    monkeypatch.setattr(tasks.send_test_notification, "delay", lambda *a: sent.append(a))

    url = f"/admin/users/{alice.id}/test-notification"
    # Chưa có kênh nào → báo lỗi rõ ràng thay vì "gửi" vào hư không.
    assert client.post(url, json={}, headers=admin_auth).status_code == 409

    db.add(
        NotificationChannel(
            user_id=alice.id, type=CHANNEL_TELEGRAM, address="111", verified_at=datetime.now(UTC)
        )
    )
    db.commit()
    r = client.post(url, json={"message": "hello"}, headers=admin_auth)
    assert r.status_code == 202
    assert sent == [(str(alice.id), "hello")]
