"""Lệnh quản trị chạy từ terminal (không qua API).

    python -m app.cli create-admin --email admin@example.com
    python -m app.cli seed-defaults

Mật khẩu admin: nhập khi được hỏi, hoặc đặt biến ADMIN_PASSWORD
(dùng khi chạy tự động, vd trong pipeline deploy).
"""

import argparse
import getpass
import os
import sys

from pydantic import EmailStr, TypeAdapter, ValidationError
from sqlalchemy import select

from app import audit, user_settings
from app.db import get_sessionmaker
from app.models import ROLE_ADMIN, DefaultSetting, User
from app.security import hash_password


def create_admin(email: str) -> int:
    # Kiểm tra email bằng đúng bộ kiểm tra của API, tránh tạo ra tài khoản mà API từ chối.
    try:
        email = TypeAdapter(EmailStr).validate_python(email).lower()
    except ValidationError as exc:
        print(f"Invalid email: {exc.errors()[0]['msg']}", file=sys.stderr)
        return 1
    password = os.environ.get("ADMIN_PASSWORD") or getpass.getpass("Admin password: ")
    if len(password) < 8:
        print("Password must be at least 8 characters", file=sys.stderr)
        return 1

    with get_sessionmaker()() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            user = User(email=email, password_hash=hash_password(password), role=ROLE_ADMIN)
            db.add(user)
            action = "created"
        else:
            # Chạy lại lệnh với email đã có: nâng lên admin + đặt lại mật khẩu.
            user.role = ROLE_ADMIN
            user.password_hash = hash_password(password)
            user.is_active = True
            user.deleted_at = None
            action = "updated"
        db.flush()
        audit.record(db, None, "cli.create_admin", user.id, {"email": email, "result": action})
        db.commit()
    print(f"Admin {email} {action}.")
    return 0


def seed_defaults() -> int:
    """Ghi cấu hình mặc định vào DB (bỏ qua key đã có). Chạy lại nhiều lần vẫn an toàn."""
    defaults = user_settings.EffectiveSettings().model_dump(mode="json")
    with get_sessionmaker()() as db:
        added = 0
        for key, value in defaults.items():
            if db.get(DefaultSetting, key) is None:
                db.add(DefaultSetting(key=key, value=value))
                added += 1
        db.commit()
    print(f"Seeded {added} default setting(s).")
    return 0


def gen_vapid() -> int:
    """In ra cặp khoá VAPID cho Web Push. Chép vào .env; KHÔNG commit khoá bí mật."""
    from app.webpush import generate_vapid_keys

    public_key, private_key = generate_vapid_keys()
    print(f"VAPID_PUBLIC_KEY={public_key}")
    print(f"VAPID_PRIVATE_KEY={private_key}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    p_admin = sub.add_parser("create-admin", help="Tạo (hoặc cập nhật) tài khoản admin")
    p_admin.add_argument("--email", required=True)
    sub.add_parser("seed-defaults", help="Ghi cấu hình mặc định vào DB")
    sub.add_parser("gen-vapid", help="Tạo cặp khoá VAPID cho Web Push")

    args = parser.parse_args()
    if args.command == "create-admin":
        return create_admin(args.email)
    if args.command == "gen-vapid":
        return gen_vapid()
    return seed_defaults()


if __name__ == "__main__":
    sys.exit(main())
