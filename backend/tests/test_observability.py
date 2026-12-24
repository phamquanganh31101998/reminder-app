import json
import logging
from datetime import UTC, datetime, timedelta

from prometheus_client import CollectorRegistry, generate_latest

from app import exporter
from app.logs import JsonFormatter, _SkipHealthChecks
from app.models import NotificationLog, Reminder, User
from app.security import hash_password


def _user(db) -> User:
    user = User(email="metrics@example.com", password_hash=hash_password("password123"))
    db.add(user)
    db.flush()
    return user


def _reminder(user: User, status: str, fire_at: datetime, sent_at: datetime | None = None):
    return Reminder(
        user_id=user.id, title="t", due_at=fire_at, fire_at=fire_at, status=status, sent_at=sent_at
    )


def _scrape() -> dict[str, float]:
    registry = CollectorRegistry()
    registry.register(exporter.ReminderCollector())
    lines = generate_latest(registry).decode().splitlines()
    return {k: float(v) for k, v in (x.rsplit(" ", 1) for x in lines if not x.startswith("#"))}


def test_empty_database_reports_zero() -> None:
    metrics = _scrape()
    assert metrics["reminder_db_up"] == 1
    assert metrics["reminder_oldest_overdue_seconds"] == 0
    assert metrics['reminders{status="failed"}'] == 0


def test_overdue_counts_only_unsent_and_due(db) -> None:
    now = datetime.now(UTC)
    user = _user(db)
    db.add_all(
        [
            _reminder(user, "pending", now - timedelta(seconds=90)),
            _reminder(user, "queued", now - timedelta(seconds=300)),
            _reminder(user, "pending", now + timedelta(hours=1)),
            _reminder(user, "failed", now - timedelta(days=1)),
            _reminder(user, "sent", now - timedelta(seconds=50), now - timedelta(seconds=10)),
            _reminder(user, "sent", now - timedelta(days=2), now - timedelta(days=1)),
        ]
    )
    db.commit()
    metrics = _scrape()
    assert metrics["reminder_overdue"] == 2
    assert 300 <= metrics["reminder_oldest_overdue_seconds"] < 310
    assert round(metrics['reminder_delivery_delay_seconds{stat="max"}']) == 40
    assert metrics['reminders{status="sent"}'] == 2


def test_notification_counter(db) -> None:
    user = _user(db)
    for status, channel in (("sent", "telegram"), ("sent", "telegram"), ("failed", None)):
        db.add(
            NotificationLog(user_id=user.id, kind="reminder", channel_type=channel, status=status)
        )
    db.commit()
    metrics = _scrape()
    name = "reminder_notifications_total"
    assert metrics[name + '{channel="telegram",kind="reminder",status="sent"}'] == 2
    assert metrics[name + '{channel="none",kind="reminder",status="failed"}'] == 1


def test_database_down_is_reported_not_raised(monkeypatch) -> None:
    def broken():
        raise RuntimeError("db down")

    monkeypatch.setattr(exporter, "get_sessionmaker", broken)
    assert _scrape() == {"reminder_db_up": 0}


def test_metrics_are_not_served_on_the_api_port(client) -> None:
    assert client.get("/metrics").status_code == 404


def test_json_log_is_one_line_with_exception() -> None:
    try:
        raise ValueError("lỗi\nhai dòng")
    except ValueError as exc:
        info = (ValueError, exc, exc.__traceback__)
    record = logging.LogRecord("app.x", logging.ERROR, "f", 1, "gửi %s", ("lỗi",), info)
    line = JsonFormatter().format(record)
    assert "\n" not in line
    entry = json.loads(line)
    assert (entry["level"], entry["logger"], entry["message"]) == ("error", "app.x", "gửi lỗi")
    assert "ValueError" in entry["exception"]


def test_successful_health_checks_are_dropped() -> None:
    def keep(path: str, code: int) -> bool:
        args = ("127.0.0.1:1", "GET", path, "1.1", code)
        msg = '%s - "%s %s HTTP/%s" %d'
        record = logging.LogRecord("uvicorn.access", logging.INFO, "f", 1, msg, args, None)
        return _SkipHealthChecks().filter(record)

    assert not keep("/readyz", 200)
    assert keep("/readyz", 503)
    assert keep("/me/reminders", 200)


def test_celery_monitor_counts_tasks_by_name() -> None:
    monitor = exporter.CeleryMonitor()
    base = {"hostname": "w1", "pid": 1, "utcoffset": 0, "clock": 1}
    now = datetime.now(UTC).timestamp()

    def event(type_: str, **extra) -> None:
        monitor.on_event({**base, "type": type_, "timestamp": now, "local_received": now, **extra})

    event("worker-heartbeat", freq=2.0)
    event("task-received", uuid="a", name="send", args="", kwargs="")
    event("task-succeeded", uuid="a", result="", runtime=0.2)
    event("task-received", uuid="b", name="send", args="", kwargs="")
    event("task-failed", uuid="b", exception="", traceback="")

    assert monitor.tasks.labels("send", "succeeded")._value.get() == 1
    assert monitor.tasks.labels("send", "failed")._value.get() == 1
    assert sum(1 for _ in monitor.state.alive_workers()) == 1
