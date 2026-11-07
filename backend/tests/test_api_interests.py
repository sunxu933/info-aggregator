"""兴趣画像与新领域推荐路由测试。"""

from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# AsyncClient 类型引用来自 conftest 的 httpx 客户端 fixture
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.testclient import TestClient  # noqa: F401  (类型注解用)

from app.models.user_interest_signal import UserInterestSignal

# client_no_auth 是 conftest 里未注入登录态的 client fixture (无 401 跳转拦截,
# 期待 401/403)。若不存在则退化用 client 并清 cookie —— 兼容不同 conftest 版本。



@pytest.mark.asyncio
async def test_track_article_click(client: AsyncClient, db_session: AsyncSession):
    """article_click 信号落行。"""
    resp = await client.post(
        "/api/v1/interests/track",
        json={"signal_type": "article_click", "article_id": 1},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"success": True}

    rows = (await db_session.execute(
        select(UserInterestSignal).where(
            UserInterestSignal.signal_type == "article_click"
        )
    )).scalars().all()
    assert len(rows) == 1
    assert rows[0].article_id == 1


@pytest.mark.asyncio
async def test_track_search_term(client: AsyncClient, db_session: AsyncSession):
    resp = await client.post(
        "/api/v1/interests/track",
        json={"signal_type": "search", "detail": {"query": "具身智能"}},
    )
    assert resp.status_code == 200

    rows = (await db_session.execute(
        select(UserInterestSignal).where(
            UserInterestSignal.signal_type == "search"
        )
    )).scalars().all()
    assert len(rows) == 1
    assert rows[0].detail == {"query": "具身智能"}


@pytest.mark.asyncio
async def test_track_rejects_unknown_type(client: AsyncClient):
    resp = await client.post(
        "/api/v1/interests/track",
        json={"signal_type": "hover"},
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_track_click_requires_article_id(client: AsyncClient):
    resp = await client.post(
        "/api/v1/interests/track",
        json={"signal_type": "article_click"},
    )
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_track_requires_auth(auth_client: AsyncClient):
    """未登录埋点 401 (无感 ≠ 无鉴权: 画像必须按用户隔离)。"""
    resp = await auth_client.post(
        "/api/v1/interests/track",
        json={"signal_type": "search", "detail": {"query": "x"}},
    )
    assert resp.status_code in (401, 403)


@pytest.mark.asyncio
async def test_recommendations_insufficient_signals(
    client: AsyncClient,
):
    """信号不足时不烧 LLM, 优雅降级并说明原因。"""
    with patch(
        "app.services.interest_service._resolve_api_key", return_value=None
    ):
        resp = await client.get("/api/v1/interests/recommendations")
    assert resp.status_code == 200
    data = resp.json()
    assert data["success"] is True
    assert data["suggestions"] == []
    assert "太少" in (data["reason"] or "")


@pytest.mark.asyncio
async def test_recommendations_returns_llm_suggestions(
    client: AsyncClient, db_session: AsyncSession
):
    """足量信号 + mock LLM -> 结构化建议列表, 已忽略的域被过滤。"""
    import json as _json

    # 铺信号: 6 次点击 + 2 个搜索 + 忽略过一个推荐名
    from app.models.user import User

    test_user = (await db_session.execute(select(User))).scalars().first()
    assert test_user is not None
    uid = str(test_user.id)
    now = datetime.now(UTC).replace(tzinfo=None)
    for term in ("具身智能", "人形机器人", "机器人学", "运动控制", "具身AI", "灵巧手"):
        db_session.add(UserInterestSignal(
            user_id=uid, signal_type="search", detail={"query": term},
            created_at=now,
        ))
    db_session.add(UserInterestSignal(
        user_id=uid, signal_type="rec_dismissed",
        detail={"name": "低空经济"}, created_at=now,
    ))
    await db_session.commit()

    llm_payload = _json.dumps([
        {
            "name": "具身智能",
            "description": "人形/移动机器人与具身 AI 产业动态",
            "keywords": {"具身智能": 1.0, "人形机器人": 0.9},
            "rationale": "用户多次点击机器人相关文章并搜索具身智能",
        },
        {"name": "低空经济", "description": "已被忽略过", "keywords": {}, "rationale": "x"},
    ], ensure_ascii=False)

    class _FakeResponse:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"choices": [{"message": {"content": llm_payload}}]}

    with patch(
        "app.services.interest_service._resolve_api_key", return_value="test-key"
    ), patch(
        "app.services.interest_service.httpx.AsyncClient"
    ) as mock_client_cls:
        mock_client = MagicMock()
        mock_client.post = AsyncMock(return_value=_FakeResponse())
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=None)
        mock_client_cls.return_value = mock_client

        resp = await client.get("/api/v1/interests/recommendations")

    assert resp.status_code == 200, resp.text
    data = resp.json()
    names = [s["name"] for s in data["suggestions"]]
    # 已忽略的"低空经济"被过滤, 只剩有效建议
    assert names == ["具身智能"]
    assert data["suggestions"][0]["keywords"]["具身智能"] == 1.0


@pytest.mark.asyncio
async def test_accept_creates_domain_and_records_signal(
    client: AsyncClient, db_session: AsyncSession
):
    """一键建域: 创建 + 落 rec_accepted + 触发发现。"""
    from app.models.domain import Domain

    fake_task = MagicMock()
    fake_task.id = "fake-task-123"
    with patch(
        "app.api.routers.interests.broker_delay", return_value=fake_task
    ) as mock_pipeline:
        resp = await client.post(
            "/api/v1/interests/accept",
            json={
                "name": "低空经济",
                "description": "无人机与低空空域管理产业",
                "keywords": {"低空经济": 1.0, "eVTOL": 0.9, "无人机": 0.85},
            },
        )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["success"] is True
    assert data["domain_name"] == "低空经济"
    assert data["discovery_task_id"] == "fake-task-123"

    domain = (await db_session.execute(
        select(Domain).where(Domain.name == "低空经济")
    )).scalar_one_or_none()
    assert domain is not None
    assert domain.status == "active"
    assert domain.keywords["低空经济"] == 1.0
    # broker_delay(discover_sources_task, domain.id) — 任务对象由延迟导入
    # 提供, 只需断言派发到了正确的域。
    assert mock_pipeline.call_count == 1
    assert mock_pipeline.call_args.args[-1] == domain.id

    accepted = (await db_session.execute(
        select(UserInterestSignal).where(
            UserInterestSignal.signal_type == "rec_accepted"
        )
    )).scalars().all()
    assert len(accepted) == 1
    assert accepted[0].detail["name"] == "低空经济"


@pytest.mark.asyncio
async def test_accept_conflicting_name_returns_409(
    client: AsyncClient, db_session: AsyncSession
):
    """同名域已存在 -> 409, 不重复创建。"""
    from app.models.domain import Domain

    db_session.add(Domain(name="已有领域", description="x", status="active"))
    await db_session.commit()
    count_before = len((await db_session.execute(
        select(Domain).where(Domain.name == "已有领域")
    )).scalars().all())

    resp = await client.post(
        "/api/v1/interests/accept",
        json={"name": "已有领域", "description": "", "keywords": {}},
    )
    assert resp.status_code == 409
    count_after = len((await db_session.execute(
        select(Domain).where(Domain.name == "已有领域")
    )).scalars().all())
    assert count_after == count_before
