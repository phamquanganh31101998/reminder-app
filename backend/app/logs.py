"""Cấu hình log chung cho API, worker, beat, bot, exporter.

LOG_FORMAT=text (mặc định, dễ đọc khi code) hoặc json (mỗi dòng một JSON, để Loki lọc theo trường).
"""

import json
import logging
import sys
from datetime import UTC, datetime

from app.config import get_settings


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "logger": record.name,
            "message": record.getMessage(),
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


class _SkipHealthChecks(logging.Filter):
    """Docker gọi /readyz mỗi 10 giây: bỏ các dòng thành công để log không bị loãng."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        return not ("/readyz" in message and message.endswith(" 200"))


def setup_logging() -> None:
    handler = logging.StreamHandler(sys.stderr)
    if get_settings().log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)

    # uvicorn tự gắn handler riêng: gỡ ra để mọi log đi qua cùng một định dạng.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    logging.getLogger("uvicorn.access").filters = [_SkipHealthChecks()]
