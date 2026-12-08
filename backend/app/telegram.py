"""Gọi Telegram Bot API trực tiếp qua HTTP (không cần thư viện bot riêng)."""

import logging
import uuid
from datetime import UTC, datetime
from enum import Enum

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import CHANNEL_TELEGRAM, NotificationChannel, TelegramLinkCode, User

API_BASE = "https://api.telegram.org"

# URL của Bot API chứa token (/bot<TOKEN>/method). httpx ghi log mọi request ở mức INFO
# kèm URL đầy đủ → token lộ ra log (terminal, docker logs, sau này cả Loki).
# Chỉ để httpx ghi từ WARNING trở lên.
logging.getLogger("httpx").setLevel(logging.WARNING)


class TelegramError(Exception):
    pass


def _api_url(method: str) -> str:
    token = get_settings().telegram_bot_token
    if not token:
        raise TelegramError("TELEGRAM_BOT_TOKEN is not configured")
    return f"{API_BASE}/bot{token}/{method}"


def call(method: str, payload: dict | None = None, timeout: float = 15.0) -> dict:
    try:
        response = httpx.post(_api_url(method), json=payload or {}, timeout=timeout)
    except httpx.HTTPError as exc:
        raise TelegramError(f"network error: {exc.__class__.__name__}") from exc
    data = response.json()
    if not data.get("ok"):
        raise TelegramError(data.get("description", f"HTTP {response.status_code}"))
    return data["result"]


def send_message(chat_id: str, text: str) -> None:
    call("sendMessage", {"chat_id": chat_id, "text": text})


# --- Liên kết tài khoản ------------------------------------------------------------


class LinkResult(Enum):
    LINKED = "linked"
    INVALID = "invalid"  # mã không tồn tại / đã dùng / hết hạn
    USER_INACTIVE = "user_inactive"


def link_chat(db: Session, code: str, chat_id: str) -> tuple[LinkResult, uuid.UUID | None]:
    """Xử lý '/start <code>': gắn chat Telegram này vào tài khoản sở hữu mã."""
    now = datetime.now(UTC)
    link = db.scalar(
        select(TelegramLinkCode).where(TelegramLinkCode.code == code).with_for_update()
    )
    if link is None or link.used_at is not None or link.expires_at <= now:
        return LinkResult.INVALID, None

    user = db.get(User, link.user_id)
    if user is None or user.deleted_at is not None or not user.is_active:
        return LinkResult.USER_INACTIVE, None

    link.used_at = now
    channel = db.scalar(
        select(NotificationChannel).where(
            NotificationChannel.type == CHANNEL_TELEGRAM, NotificationChannel.address == chat_id
        )
    )
    if channel is None:
        db.add(
            NotificationChannel(
                user_id=user.id, type=CHANNEL_TELEGRAM, address=chat_id, verified_at=now
            )
        )
    else:
        # Chat này từng gắn với tài khoản khác → chuyển sang tài khoản mới.
        channel.user_id = user.id
        channel.verified_at = now
    db.commit()
    return LinkResult.LINKED, user.id
