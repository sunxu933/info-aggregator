"""微信登录与绑定：只有一次性 code 可以证明 openid 身份。"""

import pytest

from app.api.routers import mp as mp_router
from app.core.security import get_password_hash
from app.models.user import User


@pytest.fixture(autouse=True)
def mock_wechat_code_exchange(monkeypatch):
    async def fake_code2session(code: str):
        return {"openid": code, "session_key": None}

    monkeypatch.setattr(mp_router, "_code2session", fake_code2session)


async def _mkuser(db, username: str, openid: str | None = None, password: str | None = None) -> User:
    user = User(
        username=username,
        email=f"{username}@t.local",
        password_hash=get_password_hash(password) if password else "x",
        role="admin" if username == "admin" else "user",
    )
    if openid is not None:
        user.openid = openid
    db.add(user)
    await db.flush()
    return user


@pytest.mark.asyncio
async def test_unknown_openid_never_takes_existing_account(auth_client, db_session):
    owner = await _mkuser(db_session, "admin")
    resp = await auth_client.post("/api/v1/mp/wx-login", json={"code": "openid_new_phone"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["user"]["username"].startswith("wx_")
    assert body["user"]["role"] == "user"
    assert body["user"]["id"] != str(owner.id)
    await db_session.refresh(owner)
    assert owner.openid is None


@pytest.mark.asyncio
async def test_known_openid_reuses_existing_account(auth_client, db_session):
    bound = await _mkuser(db_session, "wx_bound_user", openid="openid_known")
    resp = await auth_client.post("/api/v1/mp/wx-login", json={"code": "openid_known"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["id"] == str(bound.id)


@pytest.mark.asyncio
async def test_spoofed_openid_header_is_ignored(auth_client, db_session):
    """公网伪造的 openid 头不得覆盖一次性 code 的真实身份。"""
    bound = await _mkuser(db_session, "wx_bound_user", openid="openid_known")
    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "openid_attacker"},
        headers={"x-wx-openid": "openid_known"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["id"] != str(bound.id)
    assert resp.json()["user"]["role"] == "user"


@pytest.mark.asyncio
async def test_new_wx_account_has_own_writable_workspace(auth_client, db_session):
    resp = await auth_client.post("/api/v1/mp/wx-login", json={"code": "openid_new_user"})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    me = await auth_client.get("/api/v1/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["role"] == "user"

    created = await auth_client.post(
        "/api/v1/domains/",
        headers=headers,
        json={"name": "我的订阅", "keywords": {}},
    )
    assert created.status_code == 201, created.text
    assert created.json()["name"] == "我的订阅"


@pytest.mark.asyncio
async def test_signup_cap_rejects_new_accounts(auth_client, db_session, monkeypatch):
    existing = await _mkuser(db_session, "wx_known", openid="openid_known")

    async def _denied() -> bool:
        return False

    monkeypatch.setattr(mp_router, "_wx_signup_allowed", _denied)
    resp = await auth_client.post("/api/v1/mp/wx-login", json={"code": "openid_stranger"})
    assert resp.status_code == 429, resp.text
    resp = await auth_client.post("/api/v1/mp/wx-login", json={"code": "openid_known"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["id"] == str(existing.id)


@pytest.mark.asyncio
async def test_wechat_login_without_code_is_422(auth_client):
    resp = await auth_client.post("/api/v1/auth/wechat", json={})
    assert resp.status_code == 422, resp.text


@pytest.mark.asyncio
async def test_logged_in_user_can_bind_wechat(auth_client, db_session):
    owner = await _mkuser(db_session, "admin", password="S3cret-pw")
    login = await auth_client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "S3cret-pw"}
    )
    assert login.status_code == 200, login.text
    bind = await auth_client.post(
        "/api/v1/auth/wechat/bind",
        json={"code": "openid_new_phone"},
        headers={"x-wx-openid": "openid_attacker"},
    )
    assert bind.status_code == 200, bind.text
    assert bind.json()["user"]["id"] == str(owner.id)
    await db_session.refresh(owner)
    assert owner.openid == "openid_new_phone"
    silent = await auth_client.post("/api/v1/mp/wx-login", json={"code": "openid_new_phone"})
    assert silent.status_code == 200, silent.text
    assert silent.json()["user"]["id"] == str(owner.id)


@pytest.mark.asyncio
async def test_bind_requires_login_and_code(auth_client, db_session):
    resp = await auth_client.post("/api/v1/auth/wechat/bind", json={})
    assert resp.status_code == 401, resp.text
    await _mkuser(db_session, "admin", password="S3cret-pw")
    await auth_client.post("/api/v1/auth/login", json={"username": "admin", "password": "S3cret-pw"})
    resp = await auth_client.post("/api/v1/auth/wechat/bind", json={})
    assert resp.status_code == 422, resp.text


@pytest.mark.asyncio
async def test_one_wechat_cannot_bind_two_accounts(auth_client, db_session):
    other = await _mkuser(db_session, "wx_other", openid="openid_taken")
    await _mkuser(db_session, "alice", password="S3cret-pw")
    login = await auth_client.post("/api/v1/auth/login", json={"username": "alice", "password": "S3cret-pw"})
    assert login.status_code == 200, login.text
    resp = await auth_client.post("/api/v1/auth/wechat/bind", json={"code": "openid_taken"})
    assert resp.status_code == 409, resp.text
    await db_session.refresh(other)
    assert other.openid == "openid_taken"
