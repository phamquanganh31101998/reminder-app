"""Telegram bot: nhận lệnh "/start <mã>" để liên kết tài khoản.

Chạy:  python -m app.bot

Ở local dùng long polling (bot tự hỏi Telegram có tin nhắn mới không).
Khi đã có HTTPS công khai (Phase 3) sẽ chuyển sang webhook.
"""

import logging
import signal
import sys
import time

from app import telegram
from app.config import get_settings
from app.db import get_sessionmaker
from app.telegram import LinkResult, TelegramError

log = logging.getLogger("bot")

MESSAGES = {
    LinkResult.LINKED: "✅ Đã kết nối Telegram với tài khoản Reminder App. "
    "Bạn sẽ nhận nhắc việc tại đây.",
    LinkResult.INVALID: "❌ Mã liên kết không hợp lệ hoặc đã hết hạn. "
    "Hãy tạo link mới trong ứng dụng.",
    LinkResult.USER_INACTIVE: "❌ Tài khoản này đang bị khoá.",
}
HELP = "👋 Đây là bot của Reminder App. Hãy bấm 'Kết nối Telegram' trong ứng dụng để liên kết."

_running = True


def _stop(signum, _frame) -> None:
    # Graceful shutdown: xử lý xong lượt hiện tại rồi mới thoát.
    global _running
    log.info("received signal %s, stopping after current poll...", signum)
    _running = False


def handle_update(update: dict) -> None:
    message = update.get("message") or {}
    text = (message.get("text") or "").strip()
    chat_id = (message.get("chat") or {}).get("id")
    if chat_id is None or not text.startswith("/start"):
        return

    parts = text.split(maxsplit=1)
    if len(parts) < 2:
        telegram.send_message(str(chat_id), HELP)
        return

    with get_sessionmaker()() as db:
        result, user_id = telegram.link_chat(db, parts[1].strip(), str(chat_id))
    log.info("link attempt chat=%s result=%s user=%s", chat_id, result.value, user_id)
    telegram.send_message(str(chat_id), MESSAGES[result])


def main() -> int:
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    if not get_settings().telegram_bot_token:
        log.error("TELEGRAM_BOT_TOKEN is not set; bot cannot start")
        return 1

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    me = telegram.call("getMe")
    log.info("bot @%s started (long polling)", me.get("username"))
    # Đang ở chế độ polling thì không được có webhook.
    telegram.call("deleteWebhook")

    offset = 0
    while _running:
        try:
            updates = telegram.call("getUpdates", {"offset": offset, "timeout": 25}, timeout=35.0)
        except TelegramError as exc:
            log.warning("getUpdates failed: %s; retrying in 5s", exc)
            time.sleep(5)
            continue
        for update in updates:
            offset = update["update_id"] + 1
            try:
                handle_update(update)
            except Exception:
                log.exception("failed to handle update %s", update.get("update_id"))
    log.info("bot stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
