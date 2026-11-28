"""小程序微信登录的 openid 与账号关联策略。

规则只有一条: 一个未经认证的请求永远不能让自己挂到任何既有账号上。
未知 openid 一律新建独立的 wx_ 账号; 要让手机端与 PC 端看到同一批内容,
必须由该账号在**已登录**状态下显式调用 /auth/wechat/bind。

背景: 以前的实现会把第一个到来的未知 openid 绑到 admin 并签发管理员令牌,
而公网访问没关时 openid 头谁都能带 —— 等于管理员账号先到先得。

覆盖:
- 未知 openid + admin 未绑定 -> 新建独立账号, admin 不被占用
- 已绑定过的 openid -> 复用既有账号
- 当日新建账号达到上限 -> 429
- /auth/wechat 缺 code -> 422 (而不是 500)
- 已登录用户可以绑定; 同一微信不能绑两个账号; 未登录不能绑定
"""

import pytest

from app.core.security import get_password_hash
from app.models.user import User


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
    """未知 openid 首次登录 -> 新建独立账号, 绝不占用未绑定的 admin。"""
    owner = await _mkuser(db_session, "admin")

    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_new_phone"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["user"]["username"].startswith("wx_")
    # 2026-11-27: 新微信账号 = demo 只读观摩角色
    assert body["user"]["role"] == "demo"
    assert body["user"]["id"] != str(owner.id)

    await db_session.refresh(owner)
    assert owner.openid is None


@pytest.mark.asyncio
async def test_known_openid_reuses_existing_account(auth_client, db_session):
    """已绑定过的 openid 直接复用既有账号。"""
    bound = await _mkuser(db_session, "wx_bound_user", openid="openid_known")

    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_known"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["id"] == str(bound.id)


@pytest.mark.asyncio
async def test_new_wx_account_is_demo_role(auth_client, db_session):
    """新微信账号 = demo 只读观摩角色 (可见全部聚合内容, 写端点仍隔离)。"""
    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_new_demo"},
    )
    assert resp.status_code == 200, resp.text
    # token 在 body 里 (小程序用 Authorization header 而非 cookie)
    token = resp.json()["access_token"]
    me = await auth_client.get(
        "/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}
    )
    assert me.status_code == 200
    assert me.json()["role"] == "demo"


@pytest.mark.asyncio
async def test_signup_cap_rejects_new_accounts(auth_client, db_session, monkeypatch):
    """当日新建账号达到上限 -> 429, 不落库; 已有账号登录不受影响。"""
    import app.api.routers.mp as mp_router

    existing = await _mkuser(db_session, "wx_known", openid="openid_known")

    async def _denied() -> bool:
        return False

    monkeypatch.setattr(mp_router, "_wx_signup_allowed", _denied)

    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_stranger"},
    )
    assert resp.status_code == 429, resp.text

    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_known"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["id"] == str(existing.id)


@pytest.mark.asyncio
async def test_wechat_login_without_code_is_422(auth_client):
    """载荷缺 code 是请求错误, 不该炸成 500。"""
    resp = await auth_client.post("/api/v1/auth/wechat", json={})
    assert resp.status_code == 422, resp.text


@pytest.mark.asyncio
async def test_logged_in_user_can_bind_wechat(auth_client, db_session):
    """密码登录后绑定 -> openid 落到当前账号, 之后静默微信登录回到同一账号。"""
    owner = await _mkuser(db_session, "admin", password="S3cret-pw")

    login = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "S3cret-pw"},
    )
    assert login.status_code == 200, login.text

    # 云托管通道下网关注入 openid 头; 这里用请求头模拟网关
    bind = await auth_client.post(
        "/api/v1/auth/wechat/bind",
        json={},
        headers={"x-wx-openid": "openid_new_phone"},
    )
    assert bind.status_code == 200, bind.text
    assert bind.json()["user"]["id"] == str(owner.id)

    await db_session.refresh(owner)
    assert owner.openid == "openid_new_phone"

    silent = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_new_phone"},
    )
    assert silent.status_code == 200, silent.text
    assert silent.json()["user"]["id"] == str(owner.id)


@pytest.mark.asyncio
async def test_bind_requires_login(auth_client, db_session):
    """未登录不能绑定 —— 否则又是"谁先带个头过来谁绑定"。"""
    resp = await auth_client.post(
        "/api/v1/auth/wechat/bind",
        json={},
        headers={"x-wx-openid": "openid_stranger"},
    )
    assert resp.status_code == 401, resp.text


@pytest.mark.asyncio
async def test_one_wechat_cannot_bind_two_accounts(auth_client, db_session):
    """同一个微信已绑别的账号 -> 409, 两边的绑定都不变。"""
    other = await _mkuser(db_session, "wx_other", openid="openid_taken")
    await _mkuser(db_session, "alice", password="S3cret-pw")

    login = await auth_client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "S3cret-pw"},
    )
    assert login.status_code == 200, login.text

    resp = await auth_client.post(
        "/api/v1/auth/wechat/bind",
        json={},
        headers={"x-wx-openid": "openid_taken"},
    )
    assert resp.status_code == 409, resp.text

    await db_session.refresh(other)
    assert other.openid == "openid_taken"
