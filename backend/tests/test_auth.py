from tests.conftest import PASSWORD, login


def test_register_then_login(client):
    r = client.post("/auth/register", json={"email": "New@Example.com", "password": PASSWORD})
    assert r.status_code == 201
    assert r.json()["email"] == "new@example.com"  # email luôn lưu chữ thường
    assert r.json()["role"] == "user"

    headers = login(client, "new@example.com")
    assert client.get("/me", headers=headers).json()["email"] == "new@example.com"


def test_register_duplicate_email(client, alice):
    r = client.post("/auth/register", json={"email": "ALICE@example.com", "password": PASSWORD})
    assert r.status_code == 409


def test_register_rejects_bad_timezone(client):
    r = client.post(
        "/auth/register",
        json={"email": "x@example.com", "password": PASSWORD, "timezone": "Mars/Base"},
    )
    assert r.status_code == 422


def test_login_wrong_password_same_error_as_unknown_email(client, alice):
    wrong = client.post("/auth/login", json={"email": alice.email, "password": "nope-nope"})
    unknown = client.post("/auth/login", json={"email": "ghost@example.com", "password": "x"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


def test_requires_token(client):
    assert client.get("/me").status_code == 401
    assert client.get("/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_refresh_rotates_and_detects_reuse(client, alice):
    tokens = client.post("/auth/login", json={"email": alice.email, "password": PASSWORD}).json()

    first = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert first.status_code == 200
    new_refresh = first.json()["refresh_token"]
    assert new_refresh != tokens["refresh_token"]

    # Dùng lại token cũ (đã bị thu hồi) → bị từ chối, và mọi phiên của user bị thu hồi.
    reuse = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reuse.status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": new_refresh}).status_code == 401


def test_logout_revokes_refresh_token(client, alice):
    tokens = client.post("/auth/login", json={"email": alice.email, "password": PASSWORD}).json()
    assert (
        client.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]}).status_code
        == 204
    )
    r = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert r.status_code == 401
