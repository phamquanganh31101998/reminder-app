"""Cấu hình đọc từ biến môi trường (hoặc file .env).

Nguyên tắc fail fast: thiếu biến bắt buộc hoặc giá trị sai thì process dừng ngay
khi khởi động, thay vì chạy được một lúc rồi mới lỗi.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Bắt buộc
    database_url: str = Field(description="postgresql+psycopg://user:pass@host:5432/db")
    redis_url: str = Field(description="redis://host:6379/0")
    jwt_secret: str = Field(min_length=32)

    # Có giá trị mặc định
    access_token_minutes: int = 15
    refresh_token_days: int = 30
    scan_interval_seconds: int = 30
    # Reminder ở trạng thái "queued" quá lâu (worker chết giữa chừng) sẽ được đẩy lại.
    stuck_queued_minutes: int = 10
    max_send_attempts: int = 3
    cors_origins: list[str] = ["http://localhost:5173"]
    log_format: Literal["text", "json"] = "text"
    # Cổng riêng cho /metrics. Không để chung cổng API vì nginx chuyển mọi /api/* ra ngoài.
    metrics_port: int | None = None

    # Telegram: không bắt buộc với API, nhưng bot sẽ dừng ngay nếu thiếu.
    telegram_bot_token: str | None = None
    telegram_bot_username: str | None = None
    telegram_link_code_minutes: int = 10

    # Web Push (PWA). Tạo cặp khoá:  python -m app.cli gen-vapid
    # Không cấu hình thì API vẫn chạy, chỉ là không bật được thông báo trên PWA.
    vapid_public_key: str | None = None
    vapid_private_key: str | None = None
    # Push service (nhất là Apple) yêu cầu "sub" là mailto: hoặc https: của người vận hành.
    vapid_subject: str = "mailto:admin@example.com"

    @field_validator("vapid_subject")
    @classmethod
    def _normalize_vapid_subject(cls, value: str) -> str:
        """Điền email trần rất dễ xảy ra, mà lỗi chỉ lộ ra lúc gửi: tự thêm mailto:."""
        value = value.strip()
        if value.startswith(("mailto:", "https:")):
            return value
        if "@" in value:
            return f"mailto:{value}"
        raise ValueError("VAPID_SUBJECT must be an email, a mailto: link or an https: URL")


@lru_cache
def get_settings() -> Settings:
    return Settings()
