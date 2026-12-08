# syntax=docker/dockerfile:1
#
# Một image dùng cho cả 5 vai trò: api, worker, beat, bot, migrate (khác nhau ở `command`).
# Multi-stage: stage "builder" có uv để cài thư viện; stage cuối chỉ chép .venv + code sang,
# nên image chạy thật không có uv, cache, file build.

ARG PYTHON_VERSION=3.13

# --- Stage 1: cài thư viện vào /app/.venv ------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app

# Chỉ chép file khai báo thư viện trước: code đổi mà thư viện không đổi thì layer này
# vẫn dùng cache, build lại chỉ mất vài giây.
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-dev --no-install-project

# --- Stage 2: image chạy thật -----------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS runtime

# Không chạy bằng root: lỡ app bị khai thác thì kẻ tấn công cũng chỉ có quyền user thường.
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app

ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app

USER app
EXPOSE 8000

# Mặc định chạy API. Worker/beat/bot/migrate đổi `command` trong compose.yml.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
