"""Xuất số liệu nghiệp vụ cho Prometheus.   Chạy:  python -m app.exporter

Số liệu đọc thẳng từ Postgres mỗi lần Prometheus hỏi, KHÔNG do worker tự báo: worker chết thì
nó không báo được gì nữa, mà đó chính là lúc cần biết reminder đang bị trễ.
"""

import logging
import signal
import threading
import time
from collections.abc import Iterator

import redis
from celery.events.state import State
from prometheus_client import Counter, Histogram, start_http_server
from prometheus_client.core import REGISTRY, CounterMetricFamily, GaugeMetricFamily, Metric
from prometheus_client.registry import Collector
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_sessionmaker
from app.logs import setup_logging
from app.models import REMINDER_FAILED, REMINDER_PENDING, REMINDER_QUEUED, REMINDER_SENT

log = logging.getLogger(__name__)

STATUSES = (REMINDER_PENDING, REMINDER_QUEUED, REMINDER_SENT, REMINDER_FAILED)


def read_metrics(db: Session) -> Iterator[Metric]:
    by_status = dict(db.execute(text("SELECT status, count(*) FROM reminders GROUP BY 1")).all())
    reminders = GaugeMetricFamily("reminders", "Số reminder theo trạng thái", labels=["status"])
    for status in STATUSES:
        reminders.add_metric([status], by_status.get(status, 0))
    yield reminders

    # Đã tới giờ gửi mà chưa gửi. Bình thường dưới 30 giây (chu kỳ quét của Beat).
    count, oldest = db.execute(
        text("""
            SELECT count(*), coalesce(extract(epoch FROM max(now() - fire_at)), 0)
            FROM reminders WHERE status IN ('pending', 'queued') AND fire_at <= now()
        """)
    ).one()
    yield GaugeMetricFamily("reminder_overdue", "Số reminder tới giờ mà chưa gửi", value=count)
    yield GaugeMetricFamily(
        "reminder_oldest_overdue_seconds",
        "Reminder trễ nhất (chưa gửi) đang trễ bao nhiêu giây",
        value=float(oldest),
    )

    avg, worst = db.execute(
        text("""
            SELECT coalesce(avg(d), 0), coalesce(max(d), 0) FROM (
                SELECT extract(epoch FROM sent_at - fire_at) AS d FROM reminders
                WHERE status = 'sent' AND sent_at > now() - interval '5 minutes'
            ) t
        """)
    ).one()
    delay = GaugeMetricFamily(
        "reminder_delivery_delay_seconds",
        "Độ trễ gửi (sent_at - fire_at) của các reminder gửi trong 5 phút gần nhất",
        labels=["stat"],
    )
    delay.add_metric(["avg"], float(avg))
    delay.add_metric(["max"], float(worst))
    yield delay

    # notification_logs chỉ thêm, không xoá → số đếm chỉ tăng, đúng kiểu counter.
    sent = CounterMetricFamily(
        "reminder_notifications",
        "Số lần gửi thông báo",
        labels=["kind", "channel", "status"],
    )
    rows = db.execute(
        text("""
            SELECT kind, coalesce(channel_type, 'none'), status, count(*)
            FROM notification_logs GROUP BY 1, 2, 3
        """)
    )
    for kind, channel, status, n in rows:
        sent.add_metric([kind, channel, status], n)
    yield sent


class ReminderCollector(Collector):
    def describe(self) -> list[Metric]:
        return []  # để lúc đăng ký không phải chạm vào DB

    def collect(self) -> Iterator[Metric]:
        metrics: list[Metric] = []
        try:
            with get_sessionmaker()() as db:
                metrics = list(read_metrics(db))
            up = 1
        except Exception as exc:
            log.error("cannot read metrics from database: %s", exc.__class__.__name__)
            up = 0
        yield GaugeMetricFamily("reminder_db_up", "Exporter đọc được Postgres (1/0)", value=up)
        yield from metrics


class CeleryMonitor(Collector):
    """Nghe sự kiện Celery qua Redis: đếm task xong/lỗi, đo thời gian chạy, đếm worker còn sống."""

    def __init__(self) -> None:
        self.state = State()
        self.tasks = Counter("celery_tasks", "Số task đã chạy", ["task", "result"])
        self.runtime = Histogram("celery_task_runtime_seconds", "Thời gian chạy task", ["task"])

    def on_event(self, event: dict) -> None:
        self.state.event(event)
        result = {"task-succeeded": "succeeded", "task-failed": "failed"}.get(event["type"])
        if result is None:
            return
        # Sự kiện xong/lỗi không kèm tên task; State nhớ tên từ sự kiện "received" trước đó.
        name = self.state.tasks[event["uuid"]].name or "unknown"
        self.tasks.labels(name, result).inc()
        if "runtime" in event:
            self.runtime.labels(name).observe(event["runtime"])

    def listen_forever(self) -> None:
        from app.worker.celery_app import celery_app

        while True:
            try:
                with celery_app.connection() as conn:
                    receiver = celery_app.events.Receiver(conn, handlers={"*": self.on_event})
                    receiver.capture(limit=None, timeout=None, wakeup=True)
            except Exception as exc:
                log.warning("celery events: %s, reconnecting in 5s", exc.__class__.__name__)
                time.sleep(5)

    def describe(self) -> list[Metric]:
        return []

    def collect(self) -> Iterator[Metric]:
        workers = sum(1 for _ in self.state.alive_workers())
        yield GaugeMetricFamily("celery_workers", "Số worker còn gửi heartbeat", value=workers)
        try:
            client = redis.Redis.from_url(get_settings().redis_url, socket_timeout=2)
            yield GaugeMetricFamily(
                "celery_queue_length", "Số task đang chờ trong Redis", value=client.llen("celery")
            )
        except redis.RedisError as exc:
            log.error("cannot read queue length: %s", exc.__class__.__name__)


def main() -> None:
    setup_logging()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    REGISTRY.register(ReminderCollector())
    monitor = CeleryMonitor()
    REGISTRY.register(monitor)
    threading.Thread(target=monitor.listen_forever, daemon=True).start()
    port = get_settings().metrics_port or 9100
    start_http_server(port)
    log.info("exporter listening on :%d", port)
    stop.wait()


if __name__ == "__main__":
    main()
