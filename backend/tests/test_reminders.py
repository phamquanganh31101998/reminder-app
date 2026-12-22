from datetime import datetime


def _create(client, headers, **body):
    body.setdefault("title", "Uống nước")
    return client.post("/me/reminders", json=body, headers=headers)


def test_create_with_due_at(client, alice_auth):
    r = _create(client, alice_auth, due_at="2030-01-15T09:30:00+07:00", note="2 ly")
    assert r.status_code == 201
    data = r.json()
    assert data["all_day"] is False
    assert data["status"] == "pending"
    # Lưu UTC: 09:30 +07:00 == 02:30 UTC; mặc định không nhắc trước.
    assert datetime.fromisoformat(data["fire_at"]) == datetime.fromisoformat(
        "2030-01-15T02:30:00+00:00"
    )


def test_create_all_day_uses_default_time(client, alice_auth):
    r = _create(client, alice_auth, date="2030-01-15")
    assert r.status_code == 201
    data = r.json()
    assert data["all_day"] is True
    # Giờ nhắc mặc định cho reminder cả ngày là 08:00 theo múi giờ user (Asia/Ho_Chi_Minh).
    assert datetime.fromisoformat(data["fire_at"]) == datetime.fromisoformat(
        "2030-01-15T08:00:00+07:00"
    )


def test_requires_exactly_one_time_field(client, alice_auth):
    assert _create(client, alice_auth).status_code == 422
    both = _create(client, alice_auth, due_at="2030-01-15T09:30:00+07:00", date="2030-01-15")
    assert both.status_code == 422
    # Thời gian không kèm múi giờ bị từ chối (tránh lỗi lệch giờ).
    assert _create(client, alice_auth, due_at="2030-01-15T09:30:00").status_code == 422


def test_user_cannot_access_other_users_reminder(client, alice_auth, bob_auth):
    reminder_id = _create(client, alice_auth, date="2030-01-15").json()["id"]

    # Bob biết id nhưng vẫn không đọc / sửa / xoá được: trả 404 như thể không tồn tại.
    assert client.get(f"/me/reminders/{reminder_id}", headers=bob_auth).status_code == 404
    assert (
        client.patch(
            f"/me/reminders/{reminder_id}", json={"title": "hacked"}, headers=bob_auth
        ).status_code
        == 404
    )
    assert client.delete(f"/me/reminders/{reminder_id}", headers=bob_auth).status_code == 404
    assert client.get("/me/reminders", headers=bob_auth).json()["total"] == 0

    # Của Alice vẫn còn nguyên.
    r = client.get(f"/me/reminders/{reminder_id}", headers=alice_auth)
    assert r.status_code == 200
    assert r.json()["title"] == "Uống nước"


def test_max_reminders_limit(client, alice_auth, alice, admin_auth):
    # Giới hạn do admin đặt (user không tự đổi được, xem test_settings).
    r = client.patch(
        f"/admin/users/{alice.id}/settings", json={"max_reminders": 2}, headers=admin_auth
    )
    assert r.status_code == 200
    assert _create(client, alice_auth, date="2030-01-15").status_code == 201
    assert _create(client, alice_auth, date="2030-01-16").status_code == 201
    assert _create(client, alice_auth, date="2030-01-17").status_code == 409


def test_changing_time_resets_status(client, alice_auth, db):
    from app.models import Reminder

    reminder_id = _create(client, alice_auth, date="2030-01-15").json()["id"]
    reminder = db.get(Reminder, reminder_id)
    reminder.status, reminder.attempts = "sent", 2
    db.commit()

    r = client.patch(
        f"/me/reminders/{reminder_id}",
        json={"due_at": "2030-02-01T10:00:00+07:00"},
        headers=alice_auth,
    )
    assert r.status_code == 200
    assert r.json()["status"] == "pending"
    assert r.json()["attempts"] == 0
    assert r.json()["all_day"] is False

    # Sửa tiêu đề thì không đụng tới trạng thái.
    reminder = db.get(Reminder, reminder_id)
    db.refresh(reminder)
    reminder.status = "sent"
    db.commit()
    r = client.patch(f"/me/reminders/{reminder_id}", json={"title": "Mới"}, headers=alice_auth)
    assert r.json()["status"] == "sent"


def test_delete_reminder(client, alice_auth):
    reminder_id = _create(client, alice_auth, date="2030-01-15").json()["id"]
    assert client.delete(f"/me/reminders/{reminder_id}", headers=alice_auth).status_code == 204
    assert client.get(f"/me/reminders/{reminder_id}", headers=alice_auth).status_code == 404
