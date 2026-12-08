# Reminder App

Pet project để học DevOps. Phần business cố ý giữ đơn giản: một app nhắc việc.

```
 Web admin (React)      PWA người dùng (React)        ← 0b xong, 0c chưa làm
         └──────────┬──────────┘
              ┌─────▼─────┐
              │ API       │  FastAPI
              └──┬─────┬──┘
                 │     │
          ┌──────▼─┐ ┌─▼─────┐   ┌─────────────┐
          │Postgres│ │ Redis │◄──┤ Celery Beat │  quét reminder đến hạn mỗi 30s (CHỈ 1 bản)
          └───▲────┘ └─┬─────┘   └─────────────┘
              │        │
          ┌───┴────────▼──┐      ┌──────────────┐
          │ Celery worker │─────►│ Telegram API │◄── Telegram bot (liên kết tài khoản)
          └───────────────┘      └──────────────┘
```

## Chạy ở local (Phase 0)

Cần có: Docker, [uv](https://docs.astral.sh/uv/).

**1. Bật Postgres + Redis**

```bash
docker compose -f compose.dev.yml up -d
```

**2. Cài đặt và cấu hình backend**

```bash
cd backend
uv sync
cp .env.example .env      # rồi sửa JWT_SECRET, TELEGRAM_BOT_TOKEN, TELEGRAM_BOT_USERNAME
uv run alembic upgrade head
uv run python -m app.cli create-admin --email you@example.com
uv run python -m app.cli seed-defaults
```

**3. Chạy 4 tiến trình** (mỗi lệnh một terminal, đều trong thư mục `backend/`)

| Tiến trình | Lệnh |
|---|---|
| API | `uv run uvicorn app.main:app --reload` |
| Worker | `uv run celery -A app.worker.celery_app worker --loglevel=info` |
| Beat | `uv run celery -A app.worker.celery_app beat --loglevel=info` |
| Telegram bot | `uv run python -m app.bot` |

API docs (Swagger): http://localhost:8000/docs

**4. Thử nhanh**

1. `POST /auth/register` rồi `POST /auth/login` để lấy `access_token`. Bấm **Authorize** trong Swagger và dán token vào.
2. `POST /me/telegram/link`, mở `url` trả về, bấm **Start** trong Telegram.
3. `POST /me/reminders` với `{"title": "Thử", "due_at": "<1 phút nữa, có múi giờ>"}`.
4. Chờ tối đa 30 giây sau giờ hẹn: tin nhắn sẽ tới Telegram.

**5. Web admin** (cần Node 20+)

```bash
cd web/admin
npm install
npm run dev               # http://localhost:5173, đăng nhập bằng tài khoản admin
```

Web admin gọi API qua đường dẫn `/api`: Vite proxy `/api/*` → `http://localhost:8000/*`
(đổi bằng biến `API_PROXY_TARGET`). Nhờ vậy trình duyệt chỉ thấy một origin, không cần CORS;
khi deploy, reverse proxy (nginx/Caddy) sẽ làm đúng việc này.

Chức năng: quản lý user (tìm/lọc, tạo, đổi role, khoá/mở, đặt lại mật khẩu, xoá mềm),
cấu hình mặc định, cấu hình riêng từng user (tick "Ghi đè"), gửi thông báo thử,
xem log thông báo và audit log.

## Telegram bot

1. Trên Telegram, nhắn cho **@BotFather** → `/newbot` → đặt tên.
2. Copy token vào `TELEGRAM_BOT_TOKEN`, username của bot (không có `@`) vào `TELEGRAM_BOT_USERNAME`.

## Test và lint

```bash
cd backend
uv run pytest            # cần Postgres đang chạy (dùng DB riêng: reminder_test)
uv run ruff check .
uv run ruff format --check .

cd web/admin
npm run lint             # oxlint
npm run build            # kiểm tra kiểu TypeScript + build
```

## Ghi chú thiết kế

- **Postgres là nguồn sự thật.** Redis chỉ chở job. Mất Redis cũng không mất reminder:
  reminder bị kẹt ở `queued` quá 10 phút sẽ được Beat nhặt lại.
- **Không gửi trùng**, kể cả khi chạy nhiều worker:
  - Beat lấy reminder bằng `FOR UPDATE SKIP LOCKED`.
  - Worker khoá dòng và chỉ gửi khi status còn là `queued`.
- **Giờ gửi (`fire_at`) được tính sẵn** từ cấu hình: giờ nhắc mặc định cho reminder cả ngày,
  nhắc trước X phút, giờ yên lặng. Khi cấu hình đổi, `fire_at` của các reminder đang chờ
  được tính lại.
- **Giờ yên lặng:** reminder rơi vào khoảng này được **dời tới lúc hết giờ yên lặng**, không bị bỏ.
- **Gửi lỗi** thì thử lại sau 1 phút, rồi 2 phút. Sau 3 lần mà vẫn lỗi thì đánh dấu `failed`.
  Mọi lần gửi đều được ghi vào `notification_logs`.
- **Khoá user có hiệu lực ngay:** API đọc lại user từ DB ở mỗi request, và mọi refresh token
  của user bị thu hồi.
- **Refresh token** chỉ dùng được 1 lần (rotation). Dùng lại token cũ thì mọi phiên đăng nhập
  của user đó bị thu hồi.
- **Admin chỉ thấy số lượng** reminder của user, không thấy nội dung.
- **Mọi hành động admin** được ghi vào `audit_logs`.

## Cấu trúc thư mục

```
backend/
  app/
    main.py            FastAPI app + /healthz, /readyz
    config.py          đọc biến môi trường (fail fast)
    models.py          bảng DB (SQLAlchemy)
    api/               auth, me (reminder, cấu hình, telegram), admin
    user_settings.py   cấu hình mặc định/ghi đè + tính fire_at
    notifications.py   quét reminder đến hạn, gửi, retry, log
    telegram.py        gọi Telegram Bot API, liên kết tài khoản
    worker/            Celery app + tasks
    bot.py             tiến trình Telegram bot (long polling)
    cli.py             create-admin, seed-defaults
  alembic/             migration
  tests/
web/admin/
  src/
    api.ts             gọi API, lưu token, tự refresh khi gặp 401
    auth.tsx           đăng nhập/đăng xuất, chỉ cho admin vào
    pages/             người dùng, chi tiết user, cấu hình, log thông báo, audit log
    components/        SettingsForm (dùng chung cho mặc định và từng user), Pager
compose.dev.yml        Postgres + Redis cho môi trường dev
```
