"""LLM 真实调用健康的记录与告警。

背景: 2026-11-25 DeepSeek 余额耗尽一整天, 所有真实调用 402, 但探针把
「状态码 < 500」一律当健康, 空分率又只覆盖评分管线的一段 —— 两边同时
"健康"。这里的回归测试钉住三件事: 探针把 401/402/403 判 down,
真实调用成败落 Redis, 编排器读到账户错误就报 down。
"""
from typing import Any

import pytest

from app.services.llm_scoring import health as llm_health
from app.services.monitoring import checks as C
from app.models.domain import Domain
from app.services.monitoring import orchestrator as orch


# ---------------------------------------------------------------------------
# 探针状态分类
# ---------------------------------------------------------------------------

def test_probe_status_2xx_is_healthy():
    r = C.classify_probe_status("DeepSeek", 200, 123.0)
    assert r["status"] == "healthy"
    assert r["alarm"] is False


@pytest.mark.parametrize("code", [401, 402, 403])
def test_probe_status_account_errors_are_down(code: int):
    """余额耗尽(402)/密钥失效(401/403)必须判 down —— 这是本次事故的盲区。"""
    r = C.classify_probe_status("DeepSeek", code, 100.0)
    assert r["status"] == "down"
    assert r["alarm"] is True
    assert str(code) in r["message"]


def test_probe_status_other_4xx_and_5xx_are_degraded():
    assert C.classify_probe_status("DeepSeek", 429, 100.0)["status"] == "degraded"
    assert C.classify_probe_status("DeepSeek", 503, 100.0)["status"] == "degraded"


# ---------------------------------------------------------------------------
# 真实调用计数
# ---------------------------------------------------------------------------

class _FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}

    async def incr(self, key: str) -> int:
        self.store[key] = int(self.store.get(key, 0)) + 1
        return self.store[key]

    async def expire(self, key: str, _ttl: int) -> None:
        pass

    async def set(self, key: str, value: str, ex: int | None = None) -> bool:
        self.store[key] = value
        return True

    async def get(self, key: str):
        return self.store.get(key)


@pytest.mark.asyncio
async def test_record_and_snapshot(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr("app.db.redis.get_redis", lambda: _async_of(fake))
    await llm_health.record_llm_call("deepseek", "deepseek-chat", success=True)
    await llm_health.record_llm_call("deepseek", "deepseek-chat", success=False, status_code=429)
    snap = await llm_health.llm_call_snapshot()
    assert snap["ok"] == 1
    assert snap["failed"] == 1
    assert snap["account_error"] is None


@pytest.mark.asyncio
async def test_account_error_recorded(monkeypatch):
    fake = _FakeRedis()
    monkeypatch.setattr("app.db.redis.get_redis", lambda: _async_of(fake))
    await llm_health.record_llm_call("deepseek", "deepseek-chat", success=False, status_code=402)
    snap = await llm_health.llm_call_snapshot()
    assert snap["account_error"] and "402" in snap["account_error"]


def _async_of(value):
    async def _get():
        return value
    return _get()


# ---------------------------------------------------------------------------
# 编排器指标
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_orchestrator_account_error_is_down(monkeypatch):
    async def _snap():
        return {"ok": 0, "failed": 12, "account_error": "deepseek HTTP 402", "last_success": None}
    monkeypatch.setattr(llm_health, "llm_call_snapshot", _snap)
    r = await orch._check_llm_call_health()
    assert r["status"] == "down"


@pytest.mark.asyncio
async def test_orchestrator_high_fail_rate_is_degraded(monkeypatch):
    async def _snap():
        return {"ok": 2, "failed": 9, "account_error": None, "last_success": None}
    monkeypatch.setattr(llm_health, "llm_call_snapshot", _snap)
    r = await orch._check_llm_call_health()
    assert r["status"] == "degraded"


@pytest.mark.asyncio
async def test_orchestrator_no_data_is_healthy(monkeypatch):
    async def _snap():
        return {"ok": 0, "failed": 0, "account_error": None, "last_success": None}
    monkeypatch.setattr(llm_health, "llm_call_snapshot", _snap)
    r = await orch._check_llm_call_health()
    assert r["status"] == "healthy"


@pytest.mark.asyncio
async def test_orchestrator_redis_unavailable_is_healthy(monkeypatch):
    """Redis 不可用时显示 unknown 而不是误报。"""
    async def _snap():
        return {"ok": None, "failed": None, "account_error": None, "last_success": None, "error": "conn"}
    monkeypatch.setattr(llm_health, "llm_call_snapshot", _snap)
    r = await orch._check_llm_call_health()
    assert r["status"] == "healthy"


# ---------------------------------------------------------------------------
# 7 天窗口精排覆盖率 (刻度统一后榜单健康的核心指标)
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_coverage_full_is_healthy(db_session):
    """窗口内全部精排 -> healthy。"""
    import datetime as dt

    from sqlalchemy import select

    from app.models.article import Article
    from app.models.source import Source

    domain = Domain(name="覆盖率域-满", description="d", status="active")
    db_session.add(domain)
    await db_session.flush()
    src = Source(domain_id=domain.id, name="s", url="https://x/cov-full", is_active=True)
    db_session.add(src)
    await db_session.flush()
    today = dt.date.today()
    for i in range(10):
        db_session.add(Article(
            source_id=src.id, domain_id=domain.id, title=f"a{i}",
            url=f"https://x/cov-full/{i}", content="内容",
            score_date=today, p1_raw_score=0.5,
            processing_status="stage2_completed", p2_raw_score=0.5,
            is_duplicate=False, is_deleted=False,
        ))
    await db_session.commit()

    r = await orch._check_llm_coverage(db_session)
    assert r["status"] == "healthy"
    assert r["value"] == 1.0


@pytest.mark.asyncio
async def test_coverage_below_threshold_warns(db_session):
    """覆盖率 < 60% -> warn (配额/选文/LLM 链路需检查)。"""
    import datetime as dt

    from app.models.article import Article
    from app.models.source import Source

    domain = Domain(name="覆盖率域-低", description="d", status="active")
    db_session.add(domain)
    await db_session.flush()
    src = Source(domain_id=domain.id, name="s", url="https://x/cov-low", is_active=True)
    db_session.add(src)
    await db_session.flush()
    today = dt.date.today()
    for i in range(10):
        covered = i < 4
        db_session.add(Article(
            source_id=src.id, domain_id=domain.id, title=f"a{i}",
            url=f"https://x/cov-low/{i}", content="内容",
            score_date=today, p1_raw_score=0.5,
            processing_status="stage2_completed" if covered else "stage1_completed",
            p2_raw_score=0.5 if covered else None,
            is_duplicate=False, is_deleted=False,
        ))
    await db_session.commit()

    r = await orch._check_llm_coverage(db_session)
    assert r["status"] == "degraded"
    assert r["value"] == pytest.approx(0.4)
