# Reminder App

Pet project để học DevOps. Phần business cố ý giữ đơn giản: một app nhắc việc.

```
 Web admin (React/nginx)     PWA người dùng (React/nginx) ◄──── Push service
         └─────────────┬─────────────┘                      (Apple / Google)
                 ┌─────▼─────┐                                     ▲
                 │ API       │  FastAPI                            │ Web Push
                 └──┬─────┬──┘                                     │
                    │     │                                        │
             ┌──────▼─┐ ┌─▼─────┐   ┌─────────────┐                │
             │Postgres│ │ Redis │◄──┤ Celery Beat │  quét mỗi 30s (CHỈ 1 bản)
             └───▲────┘ └─┬─────┘   └─────────────┘                │
                 │        │                                        │
             ┌───┴────────▼──┐      ┌──────────────┐               │
             │ Celery worker │─────►│ Telegram API │◄── bot        │
             │               │──────┴──────────────┴───────────────┘
             └───────────────┘
```

## Chạy toàn bộ bằng Docker (Phase 1)

Chỉ cần Docker. Mọi thứ (Postgres, Redis, API, worker, beat, bot, web admin, PWA) chạy bằng một lệnh:

```bash
cp .env.example .env          # điền POSTGRES_PASSWORD, JWT_SECRET (openssl rand -hex 32), Telegram
docker compose run --rm --no-deps migrate python -m app.cli gen-vapid   # chép 2 dòng vào .env
docker compose up -d --build
docker compose run --rm migrate python -m app.cli create-admin --email you@example.com
```

- App người dùng (PWA): http://localhost:8081 (`APP_PORT`)
- Web admin: http://localhost:8080 (`ADMIN_PORT`)
- Swagger: http://localhost:8080/api/docs

| Service | Image | Vai trò |
|---|---|---|
| `postgres`, `redis` | chính thức | không mở cổng ra ngoài |
| `migrate` | backend | chạy 1 lần: `alembic upgrade head` + `seed-defaults`, rồi thoát |
| `api` | backend | FastAPI, healthcheck gọi `/readyz` |
| `worker` | backend | Celery worker, scale được: `--scale worker=3` |
| `beat` | backend | Celery beat, **chỉ 1 bản** |
| `bot` | backend | Telegram bot (long polling, chỉ 1 bản cho mỗi token) |
| `admin` | web/admin | nginx: phục vụ React + chuyển `/api/*` sang `api` |
| `app` | web/app | PWA người dùng, nginx giống `admin` |

Thứ tự khởi động được đảm bảo bằng `depends_on`: Postgres healthy → `migrate` chạy xong →
api/worker/beat/bot → api healthy → admin, app.

Lệnh hay dùng:

```bash
docker compose ps                     # trạng thái + health
docker compose logs -f worker         # xem log
docker compose up -d --build api      # build lại và chạy lại 1 service
docker compose down                   # dừng (giữ dữ liệu)
docker compose down -v                # dừng và XOÁ dữ liệu Postgres
```

**Build cho Oracle Cloud (ARM)** — máy build là amd64 hay arm64 đều build được cả hai:

```bash
docker buildx create --name multiarch --driver docker-container   # 1 lần
docker buildx build --builder multiarch --platform linux/amd64,linux/arm64 -t <image> ./backend
```

> Đang chạy bot ở máy (`python -m app.bot`) thì đừng chạy service `bot` cùng lúc: một token
> chỉ cho 1 tiến trình long polling (Telegram báo 409 Conflict).

## Cài app lên iPhone (Phase 0c)

App người dùng là **PWA**: trang web cài được ra màn hình chính, chạy toàn màn hình và nhận
thông báo đẩy (Web Push) như app thật. Không cần Xcode hay tài khoản Apple Developer.

Điều kiện của iOS: **iOS 16.4+**, **HTTPS**, và app phải được **thêm vào màn hình chính**
(mở bằng tab Safari thường thì không có push). iPhone không mở được `localhost` của máy tính,
nên trước khi có domain thật (Phase 3) ta mượn một **tunnel** HTTPS công khai trỏ về máy:

```bash
brew install cloudflared                              # 1 lần
cloudflared tunnel --url http://localhost:8081        # in ra https://<tên-ngẫu-nhiên>.trycloudflare.com
```

(Hoặc `ngrok http 8081`. ngrok bản miễn phí hiện thêm 1 trang cảnh báo trước khi vào app.)

Trên iPhone:

1. Mở link `https://….trycloudflare.com` bằng **Safari**, đăng ký/đăng nhập.
2. Bấm **Chia sẻ** → **Thêm vào MH chính**.
3. Mở app **Reminder** từ icon vừa thêm → **Cài đặt** → **Bật** thông báo → **Cho phép**.
4. Bấm **Gửi thử**: thông báo hiện ra, kể cả khi đã đóng app hay khoá màn hình.

Lưu ý:

- `VAPID_SUBJECT` trong `.env` nên là email thật của bạn (`mailto:...`): Apple từ chối push
  nếu giá trị này không hợp lệ.
- Mỗi lần chạy `cloudflared` là một địa chỉ mới = một "app" mới với iPhone: phải thêm lại vào
  màn hình chính và bật lại thông báo. Phase 3 (domain + HTTPS thật) sẽ hết chuyện này.
- Đừng đổi cặp khoá VAPID sau khi đã dùng: mọi thiết bị đang bật thông báo sẽ phải bật lại.

## Chạy ở local (Phase 0)

Cách này dùng khi đang code: chạy code trực tiếp trên máy, chỉ Postgres + Redis chạy bằng Docker.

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

**5. Web admin và PWA** (cần Node 20+)

```bash
cd web/admin
npm install
npm run dev               # http://localhost:5173, đăng nhập bằng tài khoản admin

cd web/app                # terminal khác
npm install
npm run dev               # http://localhost:5174, app người dùng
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

cd web/admin             # (tương tự cho web/app)
npm run lint             # oxlint
npm run build            # kiểm tra kiểu TypeScript + build
```

## CI (Phase 2)

Workflow: `.github/workflows/ci.yml`. Mọi thay đổi vào `master` đi qua PR; job `ci-ok` phải xanh mới merge được.

| Job | Chạy khi | Làm gì |
|---|---|---|
| `changes` | luôn luôn | tìm phần có thay đổi (backend, web/admin, web/app) |
| `backend` | backend đổi | ruff + pytest, với Postgres và Redis là service container |
| `web` | web đổi | lint + build, mỗi app một job |
| `image` | phần tương ứng đổi | build image, quét bằng Trivy (lỗi CRITICAL đã có bản vá → fail) |
| `ci-ok` | luôn luôn | gom kết quả các job trên |
| `publish` | chỉ trên master | build amd64 + arm64, đẩy lên GHCR |

Trên `master` thì tất cả đều chạy, để commit nào cũng có đủ 3 image:

```
ghcr.io/phamquanganh31101998/reminder-app/{backend,admin,app}:sha-<commit>   # cố định, dùng để deploy
ghcr.io/phamquanganh31101998/reminder-app/{backend,admin,app}:latest
```

Quy trình làm việc:

```bash
git switch -c ten-nhanh
git push -u origin ten-nhanh     # rồi mở PR trên GitHub
```

## Giám sát (Phase 6)

Prometheus (số liệu), Loki (log), Grafana (xem), Alertmanager (cảnh báo qua Telegram).
Điền `GRAFANA_ADMIN_PASSWORD` và `ALERT_TELEGRAM_CHAT_ID` trong `.env`, rồi:

```bash
docker compose -f compose.yml -f compose.monitoring.yml up -d
```

Muốn gõ `docker compose up -d` như thường thì bỏ dấu `#` ở dòng `COMPOSE_FILE` trong `.env`.
Mở Grafana ở http://localhost:3001 (user `admin`): trang chủ là dashboard của app.

| Cảnh báo | Khi nào |
|---|---|
| `ReminderTre` | có reminder tới giờ quá 1 phút mà chưa gửi |
| `KhongCoWorker` | không có Celery worker nào chạy trong 1 phút |
| `GuiThatBai` | hơn 3 lần gửi thất bại trong 10 phút |
| `DichVuKhongTraLoi`, `KhongDocDuocPostgres` | API/exporter/node-exporter hoặc Postgres chết |
| `KhoiDongLaiLienTuc`, `OdiaSapDay` | khởi động lại > 3 lần/15 phút, ổ đĩa còn < 10% |

Thử cảnh báo: `docker compose stop worker`, tạo reminder đến hạn ngay, đợi khoảng 2 phút.
Tìm log trong Grafana → Explore → Loki, ví dụ `{service="worker"} | json | level="warning"`.

- **Độ trễ đo từ Postgres** (tiến trình `exporter`), không do worker tự báo: worker chết thì
  không báo được gì, mà đó chính là lúc cần cảnh báo.
- **`/metrics` ở cổng riêng 9100**, không lộ ra ngoài qua nginx (`/api/metrics` trả 404).
- Prometheus giữ số liệu 15 ngày, Loki giữ log 7 ngày.
- Alertmanager chạy cùng máy: cả máy chết thì không ai báo. Cần thêm nơi kiểm tra từ bên ngoài.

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
- **Web Push:** subscription của mỗi thiết bị lưu ở `notification_channels` (type `webpush`).
  Server chỉ gửi tới endpoint của push service thật (Apple, Google, Mozilla, Microsoft),
  chặn SSRF. Push service trả 404/410 (user gỡ app, tắt quyền) thì kênh bị xoá luôn.
  Một thiết bị chỉ thuộc 1 tài khoản: đăng nhập tài khoản khác thì subscription chuyển sang.
- **User không tự nâng được giới hạn** `max_reminders`: chỉ admin đổi được.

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
    webpush.py         gửi Web Push (VAPID, mã hoá), kiểm tra endpoint
    exporter.py        số liệu cho Prometheus (reminder trễ, Celery)
    logs.py            định dạng log (text khi code, JSON trong Docker)
    worker/            Celery app + tasks
    bot.py             tiến trình Telegram bot (long polling)
    cli.py             create-admin, seed-defaults, gen-vapid
  alembic/             migration
  tests/
  Dockerfile           multi-stage, user không phải root; 1 image cho api/worker/beat/bot/migrate
web/admin/
  src/
    api.ts             gọi API, lưu token, tự refresh khi gặp 401
    auth.tsx           đăng nhập/đăng xuất, chỉ cho admin vào
    pages/             người dùng, chi tiết user, cấu hình, log thông báo, audit log
    components/        SettingsForm (dùng chung cho mặc định và từng user), Pager
  Dockerfile           build React → nginx-unprivileged
  nginx.conf           phục vụ file tĩnh + proxy /api
web/app/               PWA người dùng (cấu trúc giống web/admin)
  public/sw.js         service worker: nhận push, hiện thông báo
  public/manifest.webmanifest
  src/push.ts          xin quyền, subscribe, gửi subscription lên API
.github/workflows/ci.yml   CI: lint, test, quét image, đẩy lên GHCR (Phase 2)
compose.yml            toàn bộ stack bằng Docker (Phase 1)
compose.monitoring.yml Prometheus, Grafana, Loki, Alertmanager (Phase 6)
monitoring/            cấu hình giám sát, luật cảnh báo, dashboard
compose.dev.yml        chỉ Postgres + Redis, dùng khi code ở máy
.env.example           biến cho compose.yml
```
