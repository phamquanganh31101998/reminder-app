from datetime import datetime
from zoneinfo import ZoneInfo

from app.user_settings import EffectiveSettings, QuietHours, compute_fire_at

TZ = "Asia/Ho_Chi_Minh"


def _local(s: str) -> datetime:
    return datetime.fromisoformat(s).replace(tzinfo=ZoneInfo(TZ))


def test_lead_minutes():
    settings = EffectiveSettings(lead_minutes=15)
    fire = compute_fire_at(_local("2030-01-15T09:00"), False, TZ, settings)
    assert fire == _local("2030-01-15T08:45")


def test_quiet_hours_across_midnight_defers_to_end():
    settings = EffectiveSettings(quiet_hours=QuietHours(enabled=True, start="22:00", end="07:00"))
    # 23:30 nằm trong giờ yên lặng → dời tới 07:00 sáng hôm sau.
    assert compute_fire_at(_local("2030-01-15T23:30"), False, TZ, settings) == _local(
        "2030-01-16T07:00"
    )
    # 05:00 cũng trong giờ yên lặng → dời tới 07:00 cùng ngày.
    assert compute_fire_at(_local("2030-01-15T05:00"), False, TZ, settings) == _local(
        "2030-01-15T07:00"
    )
    # 07:00 đúng lúc hết giờ yên lặng → giữ nguyên.
    assert compute_fire_at(_local("2030-01-15T07:00"), False, TZ, settings) == _local(
        "2030-01-15T07:00"
    )


def test_quiet_hours_disabled_does_nothing():
    settings = EffectiveSettings(quiet_hours=QuietHours(enabled=False))
    assert compute_fire_at(_local("2030-01-15T23:30"), False, TZ, settings) == _local(
        "2030-01-15T23:30"
    )


def test_lead_minutes_pushing_into_quiet_hours_is_deferred():
    settings = EffectiveSettings(
        lead_minutes=60, quiet_hours=QuietHours(enabled=True, start="22:00", end="07:00")
    )
    # Việc lúc 07:30, nhắc trước 60 phút = 06:30 → rơi vào giờ yên lặng → 07:00.
    assert compute_fire_at(_local("2030-01-15T07:30"), False, TZ, settings) == _local(
        "2030-01-15T07:00"
    )


def test_all_day_uses_configured_time():
    settings = EffectiveSettings(all_day_time="06:15")
    due = _local("2030-01-15T00:00")
    assert compute_fire_at(due, True, TZ, settings) == _local("2030-01-15T06:15")


def test_user_override_merges_with_defaults(client, alice_auth):
    r = client.patch("/me/settings", json={"lead_minutes": 10}, headers=alice_auth)
    assert r.status_code == 200
    body = r.json()
    assert body["overrides"] == {"lead_minutes": 10}
    assert body["effective"]["lead_minutes"] == 10
    assert body["effective"]["all_day_time"] == "08:00"  # lấy từ mặc định

    # Gửi null để bỏ ghi đè → quay về mặc định.
    r = client.patch("/me/settings", json={"lead_minutes": None}, headers=alice_auth)
    assert r.json()["overrides"] == {}
    assert r.json()["effective"]["lead_minutes"] == 0


def test_invalid_settings_rejected(client, alice_auth):
    assert (
        client.patch("/me/settings", json={"all_day_time": "25:99"}, headers=alice_auth).status_code
        == 422
    )
    assert (
        client.patch("/me/settings", json={"lead_minutes": -5}, headers=alice_auth).status_code
        == 422
    )
    assert client.patch("/me/settings", json={}, headers=alice_auth).status_code == 422


def test_changing_defaults_recomputes_pending_reminders(client, alice_auth, admin_auth):
    reminder = client.post(
        "/me/reminders", json={"title": "Họp", "date": "2030-01-15"}, headers=alice_auth
    ).json()
    assert datetime.fromisoformat(reminder["fire_at"]) == _local("2030-01-15T08:00")

    r = client.patch("/admin/settings", json={"all_day_time": "09:30"}, headers=admin_auth)
    assert r.status_code == 200

    updated = client.get(f"/me/reminders/{reminder['id']}", headers=alice_auth).json()
    assert datetime.fromisoformat(updated["fire_at"]) == _local("2030-01-15T09:30")


def test_own_settings_change_recomputes_reminders(client, alice_auth):
    reminder = client.post(
        "/me/reminders",
        json={"title": "Gọi điện", "due_at": "2030-01-15T09:00:00+07:00"},
        headers=alice_auth,
    ).json()
    client.patch("/me/settings", json={"lead_minutes": 30}, headers=alice_auth)
    updated = client.get(f"/me/reminders/{reminder['id']}", headers=alice_auth).json()
    assert datetime.fromisoformat(updated["fire_at"]) == _local("2030-01-15T08:30")


def test_timezone_change_moves_all_day_reminder_time(client, alice_auth):
    reminder = client.post(
        "/me/reminders", json={"title": "Sinh nhật", "date": "2030-01-15"}, headers=alice_auth
    ).json()
    client.patch("/me", json={"timezone": "Asia/Tokyo"}, headers=alice_auth)
    updated = client.get(f"/me/reminders/{reminder['id']}", headers=alice_auth).json()
    # Vẫn nhắc lúc 08:00 ngày 15/01, nhưng theo giờ Tokyo (UTC+9).
    expected = datetime.fromisoformat("2030-01-15T08:00:00+09:00")
    assert datetime.fromisoformat(updated["fire_at"]) == expected


def test_user_cannot_raise_own_reminder_limit(client, alice_auth, admin_auth, alice):
    r = client.patch("/me/settings", json={"max_reminders": 9999}, headers=alice_auth)
    assert r.status_code == 403
    # Admin thì được.
    r = client.patch(
        f"/admin/users/{alice.id}/settings", json={"max_reminders": 500}, headers=admin_auth
    )
    assert r.status_code == 200
    assert r.json()["effective"]["max_reminders"] == 500
