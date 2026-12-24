"""FastAPI app.  Chạy dev:  uvicorn app.main:app --reload"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import redis
from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from prometheus_client import start_http_server
from prometheus_fastapi_instrumentator import Instrumentator
from sqlalchemy import text

from app.api import admin, auth, me
from app.config import get_settings
from app.db import get_engine
from app.logs import setup_logging

setup_logging()

# Đọc config ngay khi import: thiếu biến môi trường thì dừng luôn (fail fast).
settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    if settings.metrics_port:
        start_http_server(settings.metrics_port)
    yield


app = FastAPI(title="Reminder App API", version="0.1.0", lifespan=lifespan)
# Đếm request, đo thời gian theo từng route (nhãn là mẫu /users/{id}, không phải id thật).
Instrumentator(excluded_handlers=["/healthz", "/readyz"]).instrument(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth.router)
app.include_router(me.router)
app.include_router(admin.router)


@app.get("/healthz", tags=["health"])
def healthz() -> dict:
    """Liveness: process còn sống và trả lời được. Không kiểm tra phụ thuộc bên ngoài,
    để DB chập chờn không khiến Kubernetes restart API liên tục."""
    return {"status": "ok"}


@app.get("/readyz", tags=["health"])
def readyz(response: Response) -> dict:
    """Readiness: đã sẵn sàng nhận request chưa (DB và Redis đều kết nối được)."""
    checks: dict[str, str] = {}
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception as exc:
        checks["database"] = f"error: {exc.__class__.__name__}"
    try:
        redis.Redis.from_url(settings.redis_url, socket_timeout=2).ping()
        checks["redis"] = "ok"
    except Exception as exc:
        checks["redis"] = f"error: {exc.__class__.__name__}"

    ready = all(v == "ok" for v in checks.values())
    if not ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if ready else "unavailable", "checks": checks}
