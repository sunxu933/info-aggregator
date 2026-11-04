"""抓取失败的可诊断性与瞬时错误重试。

三个约定：

1. **失败必须留下原因** —— ``FetchTask.error_message`` 不能是 NULL。
   之前 ``fetch_source_task`` 只写 ``success``，错误信息全在
   ``result_summary`` 里，监控只看到一个失败数字，排查无从下手
   （实测 24h 内 216 次失败里 211 次 error_message 为 NULL）。

2. **瞬时错误要重试** —— DNS 抖动/超时/连接中断重试一次大概率就好了。
   这类失败走的是"正常返回"分支（不抛异常），所以以前**从不重试**。

3. **重试不算失败** —— 重试前不把记录标成 failed，否则系统的自我修复
   会被统计成失败（监控的采集成功率被自己稀释）。
"""
from contextlib import asynccontextmanager
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.fetch_task import FetchTask
from app.models.source import Source
from app.tasks.fetch_tasks import (
    _extract_fetch_error,
    _is_transient_fetch_error,
)


def _make_db_context_patch(db_session: AsyncSession):
    @asynccontextmanager
    async def _mock_get_db_context():
        yield db_session

    return _mock_get_db_context


def patch_db_context(db_session: AsyncSession):
    from unittest.mock import patch

    return patch(
        "app.tasks.fetch_tasks.get_db_context",
        _make_db_context_patch(db_session),
    )


@pytest.mark.unit
class TestExtractFetchError:
    """两种返回形状都要能取出原因。"""

    def test_error_string_shape(self) -> None:
        assert (
            _extract_fetch_error({"success": False, "error": "Source not found"})
            == "Source not found"
        )

    def test_errors_list_shape(self) -> None:
        result = {"success": False, "errors": ["timeout on a", "timeout on b"]}
        got = _extract_fetch_error(result)
        assert got is not None
        assert "timeout on a" in got
        assert "timeout on b" in got

    def test_missing_reason_returns_none(self) -> None:
        assert _extract_fetch_error({"success": False}) is None

    def test_empty_reason_returns_none(self) -> None:
        assert _extract_fetch_error({"success": False, "error": "   "}) is None

    def test_success_result_has_no_reason(self) -> None:
        assert _extract_fetch_error({"success": True, "articles_added": 3}) is None


@pytest.mark.unit
class TestTransientErrorDetection:
    """瞬时错误判定。"""

    @pytest.mark.parametrize(
        "reason",
        [
            "DNS resolution failed for host 'www.gov.cn'",
            "Temporary failure in name resolution",
            "Read timeout after 30s",
            "Connection reset by peer",
            "Server disconnected without sending a response",
        ],
    )
    def test_transient(self, reason: str) -> None:
        assert _is_transient_fetch_error(reason) is True

    @pytest.mark.parametrize(
        "reason",
        [
            "404 Not Found",
            "403 Forbidden (robots.txt disallows)",
            "No links found in page",
            "Source is not healthy",
            "",
        ],
    )
    def test_not_transient(self, reason: str) -> None:
        assert _is_transient_fetch_error(reason) is False

    def test_none_is_not_transient(self) -> None:
        assert _is_transient_fetch_error(None) is False


@pytest.mark.unit
class TestRetryReusesSameRecord:
    """重试要复用同一条 FetchTask 记录，而不是新建一条。

    重试前把记录退回 pending（而不是标成 failed）：一是系统的自我修复
    不该被统计成失败，二是重试时能接上同一条记录 —— 否则同一信源会留下
    一条永远 pending 的孤儿记录 + 一条新记录。
    """

    @pytest.mark.asyncio
    async def test_pending_row_is_reclaimed(
        self, db_session: AsyncSession
    ) -> None:
        from app.tasks.fetch_tasks import _claim_fetch_task_row

        source = Source(
            name="src-retry",
            url="https://example.com/retry",
            source_type="web",
            status="active",
            is_active=True,
        )
        db_session.add(source)
        await db_session.flush()

        row = FetchTask(
            source_id=source.id,
            domain_id=None,
            task_type="incremental",
            status="running",
            retry_count=0,
            max_retries=3,
        )
        db_session.add(row)
        await db_session.flush()
        original_id = row.id

        # 首次调用（retry_count=0）不复用 running 行 —— 那是别的任务
        first = await _claim_fetch_task_row(
            db_session, source.id, retry_count=0, max_retries=3
        )
        assert first != original_id

        # 重试前把原记录退回 pending
        row.status = "pending"
        await db_session.flush()

        # 重试时（retry_count>0）必须复用那条 pending 行
        second = await _claim_fetch_task_row(
            db_session, source.id, retry_count=1, max_retries=3
        )
        assert second == original_id

        await db_session.refresh(row)
        assert row.retry_count == 1
        assert row.status == "running"

    @pytest.mark.asyncio
    async def test_mark_pending_resets_status(
        self, db_session: AsyncSession
    ) -> None:
        from app.tasks.fetch_tasks import _mark_fetch_task_pending

        source = Source(
            name="src-pending",
            url="https://example.com/pending",
            source_type="web",
            status="active",
            is_active=True,
        )
        db_session.add(source)
        await db_session.flush()

        row = FetchTask(
            source_id=source.id,
            domain_id=None,
            task_type="incremental",
            status="running",
        )
        db_session.add(row)
        await db_session.flush()

        with patch_db_context(db_session):
            _mark_fetch_task_pending(row.id)

        await db_session.flush()
        await db_session.refresh(row)
        assert row.status == "pending"
        assert row.completed_at is None


@pytest.mark.unit
class TestFailedRecordKeepsReason:
    """失败记录必须带原因。"""

    @pytest.mark.asyncio
    async def test_error_message_is_written(
        self, db_session: AsyncSession
    ) -> None:
        from app.tasks.fetch_tasks import _finish_fetch_task_record

        source = Source(
            name="src-err",
            url="https://example.com/err",
            source_type="web",
            status="active",
            is_active=True,
        )
        db_session.add(source)
        await db_session.flush()

        row = FetchTask(
            source_id=source.id,
            domain_id=None,
            task_type="incremental",
            status="running",
        )
        db_session.add(row)
        await db_session.flush()

        with patch_db_context(db_session):
            _finish_fetch_task_record(
                row.id,
                success=False,
                error_message="DNS resolution failed for host 'www.gov.cn'",
                summary={"success": False, "error": "DNS resolution failed"},
            )

        await db_session.flush()
        await db_session.refresh(row)
        assert row.status == "failed"
        assert row.error_message is not None
        assert "DNS resolution failed" in row.error_message


@pytest.mark.unit
class TestFetchSourceTaskWritesReason:
    """端到端：抓取返回失败时，FetchTask 要带上原因。"""

    @pytest.mark.asyncio
    async def test_failed_result_records_error(
        self, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from app.tasks import fetch_tasks

        source = Source(
            name="src-e2e",
            url="https://example.com/e2e",
            source_type="web",
            status="active",
            is_active=True,
        )
        db_session.add(source)
        await db_session.flush()

        async def _fake_fetch(_source_id: int) -> dict[str, Any]:
            return {
                "success": False,
                "source_id": source.id,
                # 非瞬时错误（404）→ 不触发重试，直接记失败
                "error": "404 Not Found",
                "articles_found": 0,
                "articles_added": 0,
                "articles_skipped": 0,
            }

        monkeypatch.setattr(fetch_tasks, "_fetch_source_async", _fake_fetch)

        task = fetch_tasks.fetch_source_task
        # 直接调底层函数（绕过 celery 的 self.retry / request 上下文）
        with patch_db_context(db_session):
            result = fetch_tasks.fetch_source_task.run(source.id)
        assert result["success"] is False

        rows = (
            await db_session.execute(
                FetchTask.__table__.select().where(
                    FetchTask.__table__.c.source_id == source.id
                )
            )
        ).all()
        assert rows, "没有生成 FetchTask 记录"
        last = rows[-1]
        assert last.status == "failed"
        assert "404" in (last.error_message or "")

        assert task is not None
