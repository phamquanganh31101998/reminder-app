"""Web Push: gửi thông báo tới trình duyệt / PWA trên iPhone.

Cách Web Push hoạt động:
  1. Trình duyệt (PWA) xin quyền thông báo, rồi "subscribe" với push service của hãng
     (Apple: web.push.apple.com, Chrome: fcm.googleapis.com, Firefox: mozilla...).
     Kết quả là một subscription: {endpoint, keys: {p256dh, auth}}.
  2. PWA gửi subscription đó lên API, ta lưu vào notification_channels (type=webpush).
  3. Khi cần nhắc, worker mã hoá nội dung bằng keys của subscription, ký bằng khoá VAPID
     của server, rồi POST tới `endpoint`. Push service chuyển tới thiết bị, service worker
     của PWA nhận sự kiện "push" và hiện thông báo.

VAPID = cặp khoá chứng minh "thông báo này đúng là từ server của tôi". Khoá công khai
đưa cho trình duyệt lúc subscribe; khoá bí mật chỉ server giữ. Tạo bằng:
    python -m app.cli gen-vapid
"""

import base64
import json
from urllib.parse import urlsplit

from pywebpush import WebPushException, webpush

from app.config import get_settings

# Chỉ chấp nhận endpoint của các push service thật. Nếu không kiểm tra, ai đó có thể đăng ký
# "endpoint" là http://postgres:5432 hay một địa chỉ nội bộ, và worker sẽ ngoan ngoãn gửi
# request tới đó (lỗ hổng SSRF).
ALLOWED_PUSH_HOSTS = (
    "web.push.apple.com",  # Safari / PWA trên iPhone
    "fcm.googleapis.com",  # Chrome, Edge, Android
    "updates.push.services.mozilla.com",  # Firefox
    "notify.windows.com",  # Edge cũ trên Windows (*.notify.windows.com)
)


class WebPushNotConfigured(Exception):
    pass


class SubscriptionGone(Exception):
    """Push service báo subscription không còn (user gỡ app, tắt quyền...): nên xoá kênh."""


def is_allowed_endpoint(endpoint: str) -> bool:
    parts = urlsplit(endpoint)
    if parts.scheme != "https" or not parts.hostname:
        return False
    host = parts.hostname.lower()
    return any(host == h or host.endswith("." + h) for h in ALLOWED_PUSH_HOSTS)


def subscription_address(endpoint: str, p256dh: str, auth: str) -> str:
    """Chuỗi JSON lưu vào notification_channels.address (sắp xếp key cố định để so sánh được)."""
    return json.dumps(
        {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}, sort_keys=True
    )


def endpoint_of(address: str) -> str:
    return json.loads(address)["endpoint"]


def split_text(text: str) -> tuple[str, str]:
    """Dòng đầu làm tiêu đề thông báo, phần còn lại làm nội dung."""
    title, _, body = text.partition("\n")
    return title, body


def send(address: str, text: str) -> None:
    """Sender cho kênh webpush (cùng chữ ký với telegram.send_message)."""
    settings = get_settings()
    if not (settings.vapid_private_key and settings.vapid_public_key):
        raise WebPushNotConfigured("VAPID keys are not configured")

    subscription = json.loads(address)
    if not is_allowed_endpoint(subscription.get("endpoint", "")):
        raise SubscriptionGone("endpoint is not an allowed push service")

    title, body = split_text(text)
    payload = json.dumps({"title": title, "body": body, "url": "/"})
    try:
        webpush(
            subscription_info=subscription,
            data=payload,
            vapid_private_key=settings.vapid_private_key,
            vapid_claims={"sub": settings.vapid_subject},
            ttl=60 * 60,  # thiết bị offline quá 1 giờ thì thôi, nhắc trễ quá cũng vô nghĩa
            timeout=10,
        )
    except WebPushException as exc:
        status = exc.response.status_code if exc.response is not None else None
        if status in (404, 410):
            raise SubscriptionGone(f"subscription expired (HTTP {status})") from exc
        # Không đưa nguyên exc vào message: có thể chứa URL endpoint (định danh thiết bị).
        raise RuntimeError(f"web push failed (HTTP {status})") from exc


def generate_vapid_keys() -> tuple[str, str]:
    """Trả về (public_key, private_key), dạng base64url như trình duyệt và pywebpush cần."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    private_raw = key.private_numbers().private_value.to_bytes(32, "big")
    public_raw = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )

    def b64(data: bytes) -> str:
        return base64.urlsafe_b64encode(data).rstrip(b"=").decode()

    return b64(public_raw), b64(private_raw)
