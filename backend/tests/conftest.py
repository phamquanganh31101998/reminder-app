import os

# Phải đặt biến môi trường TRƯỚC khi import app (config đọc lúc import).
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://reminder:reminder@localhost:5432/reminder_test"
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/15")
os.environ["JWT_SECRET"] = "test-secret-" + "x" * 40
os.environ["TELEGRAM_BOT_TOKEN"] = ""
os.environ["TELEGRAM_BOT_USERNAME"] = "test_reminder_bot"

from collections.abc import Iterator  # noqa: E402
from pathlib import Path  # noqa: E402

import pytest  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from alembic import command  # noqa: E402
from app.db import Base, get_engine, get_sessionmaker  # noqa: E402
from app.main import app  # noqa: E402
from app.models import ROLE_ADMIN, User  # noqa: E402
from app.security import hash_password  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[1]
PASSWORD = "password123"


@pytest.fixture(scope="session", autouse=True)
def _migrate() -> None:
    """Dựng schema bằng chính các file migration (test luôn cả migration)."""
    with get_engine().begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["database_url"] = os.environ["DATABASE_URL"]
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    yield
    names = ", ".join(t.name for t in Base.metadata.sorted_tables)
    with get_engine().begin() as conn:
        conn.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))


@pytest.fixture
def db() -> Iterator[Session]:
    with get_sessionmaker()() as session:
        yield session


@pytest.fixture
def client() -> TestClient:
    return TestClient(app)


# --- Helpers ---------------------------------------------------------------------


def make_user(db: Session, email: str, role: str = "user", tz: str = "Asia/Ho_Chi_Minh") -> User:
    user = User(email=email, password_hash=hash_password(PASSWORD), role=role, timezone=tz)
    db.add(user)
    db.commit()
    return user


def login(client: TestClient, email: str) -> dict[str, str]:
    response = client.post("/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def alice(db: Session) -> User:
    return make_user(db, "alice@example.com")


@pytest.fixture
def bob(db: Session) -> User:
    return make_user(db, "bob@example.com")


@pytest.fixture
def admin(db: Session) -> User:
    return make_user(db, "admin@example.com", role=ROLE_ADMIN)


@pytest.fixture
def alice_auth(client: TestClient, alice: User) -> dict[str, str]:
    return login(client, alice.email)


@pytest.fixture
def bob_auth(client: TestClient, bob: User) -> dict[str, str]:
    return login(client, bob.email)


@pytest.fixture
def admin_auth(client: TestClient, admin: User) -> dict[str, str]:
    return login(client, admin.email)
