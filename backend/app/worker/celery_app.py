"""Cấu hình Celery.

Chạy worker:  celery -A app.worker.celery_app worker --loglevel=info
Chạy beat:    celery -A app.worker.celery_app beat --loglevel=info   (CHỈ 1 bản!)
"""

from celery import Celery, signals

from app.config import get_settings
from app.logs import setup_logging

settings = get_settings()

celery_app = Celery("reminder", broker=settings.redis_url, include=["app.worker.tasks"])

celery_app.conf.update(
    timezone="UTC",
    enable_utc=True,
    # Không cần lưu kết quả task: trạng thái thật nằm trong Postgres.
    task_ignore_result=True,
    # Worker chỉ xác nhận (ack) task sau khi làm xong. Worker chết giữa chừng thì task
    # được giao lại thay vì mất. Đổi lại task có thể chạy 2 lần → code phải chịu được
    # điều đó (deliver_reminder kiểm tra status trước khi gửi).
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    # Mỗi worker process chỉ giữ trước 1 task: task chia đều hơn khi scale nhiều worker.
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    # Phát sự kiện task (nhận, xong, lỗi) để app.exporter đếm.
    worker_send_task_events=True,
    task_send_sent_event=True,
    beat_schedule={
        "scan-due-reminders": {
            "task": "app.worker.tasks.scan_due_reminders",
            "schedule": float(settings.scan_interval_seconds),
            # Nếu worker quá tải, task quét cũ hết hạn thay vì dồn đống trong queue.
            "options": {"expires": float(settings.scan_interval_seconds)},
        },
    },
)


@signals.setup_logging.connect
def _configure_logging(**_: object) -> None:
    """Có hàm nghe signal này thì Celery không tự cấu hình log nữa → dùng chung định dạng."""
    setup_logging()


# `celery -A app.worker.celery_app` tìm biến tên `app` hoặc `celery`.
app = celery_app
