"""小程序微信登录的 openid 绑定策略。

背景: 本平台是单人多终端的自用系统 —— 手机端与 PC 端必须看到同一批领域/信源/
文章。内容按 Source.user_id 归属隔离, 若给微信另建一个空账号, 手机端信息流会是
空的。因此首次微信登录把 openid 绑定到"平台所有者"账号 (MP_OWNER_USERNAME)。

覆盖:
- 未知 openid + 所有者未绑定 -> 绑定并签发所有者 token
- 所有者已绑定别的 openid -> 不覆盖, 另建独立账号
- MP_OWNER_USERNAME 为空 -> 不绑定, 另建独立账号
- 所有者账号不存在 -> 退回另建独立账号
"""

import pytest

from app.models.user import User


async def _mkuser(db, username: str, openid: str | None = None) -> User:
    user = User(
        username=username,
        email=f"{username}@t.local",
        password_hash="x",
        role="admin" if username == "admin" else "user",
    )
    if openid is not None:
        user.openid = openid
    db.add(user)
    await db.flush()
    return user


@pytest.mark.asyncio
async def test_unknown_openid_binds_to_owner(auth_client, db_session, monkeypatch):
    """未知 openid 首次登录 -> 绑定到所有者账号, 拿到所有者的 token。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "mp_owner_username", "admin")
    owner = await _mkuser(db_session, "admin")

    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_new_phone"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["user"]["id"] == str(owner.id)
    assert body["user"]["username"] == "admin"

    await db_session.refresh(owner)
    assert owner.openid == "openid_new_phone"


@pytest.mark.asyncio
async def test_owner_already_bound_does_not_get_overwritten(
    auth_client, db_session, monkeypatch
):
    """所有者已绑定别的 openid -> 不覆盖, 新建独立账号。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "mp_owner_username", "admin")
    owner = await _mkuser(db_session, "admin", openid="openid_old_phone")

    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_other_phone"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["user"]["username"].startswith("wx_")
    assert body["user"]["id"] != str(owner.id)

    await db_session.refresh(owner)
    assert owner.openid == "openid_old_phone"


@pytest.mark.asyncio
async def test_blank_owner_username_creates_separate_user(
    auth_client, db_session, monkeypatch
):
    """MP_OWNER_USERNAME 置空 -> 不绑定, 新建独立账号。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "mp_owner_username", "")
    await _mkuser(db_session, "admin")

    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_standalone"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["username"].startswith("wx_")


@pytest.mark.asyncio
async def test_missing_owner_falls_back_to_new_user(
    auth_client, db_session, monkeypatch
):
    """所有者账号不存在 -> 退回新建独立账号, 不报 500。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "mp_owner_username", "does_not_exist")

    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_no_owner"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["username"].startswith("wx_")


@pytest.mark.asyncio
async def test_known_openid_reuses_existing_account(
    auth_client, db_session, monkeypatch
):
    """已绑定过的 openid 直接复用既有账号, 不再走绑定分支。"""
    from app.core.config import settings

    monkeypatch.setattr(settings, "mp_owner_username", "admin")
    await _mkuser(db_session, "admin")
    bound = await _mkuser(db_session, "wx_bound_user", openid="openid_known")

    resp = await auth_client.post(
        "/api/v1/mp/wx-login",
        json={"code": "dummy"},
        headers={"x-wx-openid": "openid_known"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["user"]["id"] == str(bound.id)
