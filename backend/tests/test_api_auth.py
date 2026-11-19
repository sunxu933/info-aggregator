"""
Tests for the auth router (register / login / me).
"""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_register_creates_user(auth_client: AsyncClient):
    """POST /auth/register creates a new user and returns 201."""
    resp = await auth_client.post(
        "/api/v1/auth/register",
        json={
            "username": "alice",
            "email": "alice@example.com",
            "password": "secret123",
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["username"] == "alice"
    assert data["email"] == "alice@example.com"
    assert data["role"] == "admin"  # first user becomes admin
    assert "password_hash" not in data
    assert "password" not in data


@pytest.mark.asyncio
async def test_first_user_is_admin_second_is_user(auth_client: AsyncClient):
    """The first registered user becomes admin, subsequent ones are plain users."""
    await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "first", "email": "first@example.com", "password": "pw123456"},
    )
    resp = await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "second", "email": "second@example.com", "password": "pw123456"},
    )
    assert resp.status_code == 201
    assert resp.json()["role"] == "user"


@pytest.mark.asyncio
async def test_register_duplicate_username_conflict(auth_client: AsyncClient):
    """Duplicate username returns 409."""
    payload = {"username": "dup", "email": "dup@example.com", "password": "pw123456"}
    await auth_client.post("/api/v1/auth/register", json=payload)
    resp = await auth_client.post("/api/v1/auth/register", json=payload)
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_register_duplicate_email_conflict(auth_client: AsyncClient):
    """Duplicate email returns 409 even with a different username."""
    await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "u1x", "email": "same@example.com", "password": "pw123456"},
    )
    resp = await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "u2x", "email": "same@example.com", "password": "pw123456"},
    )
    assert resp.status_code == 409


@pytest.mark.asyncio
async def test_register_short_password_rejected(auth_client: AsyncClient):
    """Password shorter than 6 chars fails validation (422)."""
    resp = await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "short", "email": "short@example.com", "password": "12345"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_login_returns_token(auth_client: AsyncClient):
    """POST /auth/login with correct credentials returns a JWT."""
    await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "bob", "email": "bob@example.com", "password": "secret123"},
    )
    resp = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "bob", "password": "secret123"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["token_type"] == "bearer"
    assert data["access_token"]
    assert data["user"]["username"] == "bob"


@pytest.mark.asyncio
async def test_login_with_email(auth_client: AsyncClient):
    """Login accepts email in the username field too."""
    await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "carol", "email": "carol@example.com", "password": "secret123"},
    )
    resp = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "carol@example.com", "password": "secret123"},
    )
    assert resp.status_code == 200
    assert resp.json()["access_token"]


@pytest.mark.asyncio
async def test_login_wrong_password(auth_client: AsyncClient):
    """Wrong password returns 401."""
    await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "dave", "email": "dave@example.com", "password": "secret123"},
    )
    resp = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "dave", "password": "WRONG"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_login_unknown_user(auth_client: AsyncClient):
    """Login for a non-existent user returns 401."""
    resp = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "ghost", "password": "whatever"},
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_me_requires_token(auth_client: AsyncClient):
    """GET /auth/me without a token returns 401."""
    resp = await auth_client.get("/api/v1/auth/me")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_me_returns_current_user(auth_client: AsyncClient):
    """GET /auth/me with a valid token returns the user profile."""
    await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "erin", "email": "erin@example.com", "password": "secret123"},
    )
    login = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "erin", "password": "secret123"},
    )
    token = login.json()["access_token"]

    resp = await auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["username"] == "erin"
    assert "password_hash" not in data


@pytest.mark.asyncio
async def test_me_invalid_token(auth_client: AsyncClient):
    """GET /auth/me with a bogus token returns 401."""
    resp = await auth_client.get(
        "/api/v1/auth/me",
        headers={"Authorization": "Bearer not.a.real.token"},
    )
    assert resp.status_code == 401

@pytest.mark.asyncio
async def test_login_sets_httponly_session_cookie(auth_client: AsyncClient):
    """2026-11-06 cookie 会话迁移: login 下发 HttpOnly access_token cookie."""
    reg = await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "cookieuser", "email": "cookie@example.com",
              "password": "S3curePass!x"},
    )
    assert reg.status_code == 201, reg.text

    resp = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "cookieuser", "password": "S3curePass!x"},
    )
    assert resp.status_code == 200
    set_cookie = resp.headers.get("set-cookie", "")
    assert "access_token=" in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()


@pytest.mark.asyncio
async def test_me_accepts_session_cookie_without_header(auth_client: AsyncClient):
    """HttpOnly cookie 即可作为 /auth/me 的唯一凭证 (无 Authorization 头)."""
    await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "cookyme", "email": "cookyme@example.com",
              "password": "S3curePass!x"},
    )
    login = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "cookyme", "password": "S3curePass!x"},
    )
    assert login.status_code == 200

    # AsyncClient 自动回传 cookie 域内的 set-cookie; 显式去掉 Authorization 头
    resp = await auth_client.get("/api/v1/auth/me")
    assert resp.status_code == 200, resp.text
    assert resp.json()["username"] == "cookyme"


@pytest.mark.asyncio
async def test_logout_clears_session_cookie(auth_client: AsyncClient):
    """logout 清除会话 cookie, 之后 /auth/me 回到 401."""
    await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "cookieout", "email": "cookieout@example.com",
              "password": "S3curePass!x"},
    )
    login = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "cookieout", "password": "S3curePass!x"},
    )
    assert login.status_code == 200
    assert (await auth_client.get("/api/v1/auth/me")).status_code == 200

    out = await auth_client.post("/api/v1/auth/logout")
    assert out.status_code == 200
    assert out.json() == {"success": True}

    resp = await auth_client.get("/api/v1/auth/me")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_admin_endpoint_accepts_session_cookie(auth_client: AsyncClient):
    await auth_client.post(
        "/api/v1/auth/register",
        json={"username": "cookieadmin", "email": "cookieadmin@example.com",
              "password": "S3curePass!x"},
    )
    login = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "cookieadmin", "password": "S3curePass!x"},
    )
    assert login.status_code == 200
    response = await auth_client.get("/api/v1/admin/stats")
    assert response.status_code == 200, response.text
