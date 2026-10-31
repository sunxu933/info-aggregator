"""One-off: shadow-DB rehearsal for the Stage-2 date-window change.

Copies the live database's users/domains/sources/articles into the shadow
database, then runs the **whole** scoring pipeline there twice:

  OLD: candidate query without a date window (the behaviour before today)
  NEW: candidate query restricted to the target score_date

with a deterministic stub LLM (no API calls, no cost), and prints the two
resulting Top20 sets side by side.

The shadow DB is a throwaway copy; the live database is never written to.
"""
import asyncio
import json
import os
import sys
import zlib
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BACKEND = Path(__file__).resolve().parent.parent
SHADOW_DB = os.environ.get("PROBE_SHADOW_DB", "info_aggregator_shadow")
TARGET_DATE = os.environ.get("TARGET_DATE", "2026-10-30")

# Point the app at the shadow DB and an isolated Redis db BEFORE importing it.
os.environ["DATABASE_URL"] = f"postgresql+asyncpg://postgres:postgres@localhost:5433/{SHADOW_DB}"
os.environ["REDIS_URL"] = "redis://127.0.0.1:6379/13"
os.environ["CELERY_BROKER_URL"] = "redis://127.0.0.1:6379/13"
os.environ["CELERY_RESULT_BACKEND"] = "redis://127.0.0.1:6379/13"
sys.path.insert(0, str(BACKEND))


def _stub_scores(articles: list[dict]) -> list[dict]:
    """Deterministic per-article scores, stable across processes."""
    out = []
    for a in articles:
        h = zlib.crc32((a.get("title") or "").encode("utf-8"))
        out.append(
            {
                "depth_score": round((h % 100) / 100, 4),
                "uniqueness_score": round(((h // 100) % 100) / 100, 4),
                "relevance_score": round(((h // 10_000) % 100) / 100, 4),
                "reasoning": "stub",
            }
        )
    return out


class _StubLLM:
    provider_name = "stub"
    model = "stub-model"

    async def batch_score(self, articles, domain, batch_size=10):
        return _stub_scores(articles)


async def main() -> None:
    from sqlalchemy import text

    from app.db.base import engine, get_db_context
    from app.tasks import scoring_tasks as st

    print(f"影子库 = {engine.url.database}")
    async with engine.connect() as c:
        n = (await c.execute(text("SELECT count(*) FROM articles"))).scalar()
        v = (await c.execute(text("SELECT version_num FROM alembic_version"))).scalar()
    print(f"  articles = {n}, alembic = {v}")

    # --- stub the LLM (no network, no cost, deterministic) ---
    st.create_llm_client = lambda provider: _StubLLM()

    async def run_pipeline(label: str, use_date_window: bool) -> list[dict]:
        # 每轮之前清掉 LLM 日计数器 —— 否则上一轮把配额吃光, 下一轮整批降级,
        # 两轮条件就不一样了, 对照毫无意义。
        from redis.asyncio import from_url

        from app.core.config import settings as _s

        r = from_url(_s.redis_url, decode_responses=True)
        async for k in r.scan_iter(match="llm:calls:*"):
            await r.delete(k)
        await r.aclose()

        async with get_db_context() as db:
            await db.execute(
                text(
                    "UPDATE articles SET p2_raw_score=NULL, p2_depth_score=NULL, "
                    "p2_uniqueness_score=NULL, p2_relevance_score=NULL, "
                    "p2_citation_score=NULL, p2_cross_link_score=NULL, "
                    "final_rank_score=NULL, final_rank_confidence=NULL, "
                    "final_rank_percentile=NULL, is_top20=false, daily_rank=NULL, "
                    "processing_status='stage1_completed'"
                )
            )
            await db.commit()

        if use_date_window:
            # 真实路径: 新的日期窗口逻辑
            await st._score_stage2_all_domains(date=TARGET_DATE, candidate_count=100)
        else:
            # 旧路径: 把日期窗口临时摘掉, 复原修复前的选文
            original = st._stage2_candidate_filters

            def _no_window(domain_id, score_date):
                from sqlalchemy import and_

                from app.models.article import Article, ProcessingStatus

                return and_(
                    Article.domain_id == domain_id,
                    Article.p1_raw_score.is_not(None),
                    Article.processing_status.in_([
                        ProcessingStatus.STAGE1_COMPLETED,
                        ProcessingStatus.STAGE2_FAILED,
                    ]),
                    Article.is_duplicate == False,
                    Article.is_deleted == False,
                )

            st._stage2_candidate_filters = _no_window
            try:
                await st._score_stage2_all_domains(date=TARGET_DATE, candidate_count=100)
            finally:
                st._stage2_candidate_filters = original

        # 聚合 + Top20
        await st._aggregate_scores_all_domains(date=TARGET_DATE)
        await st._generate_top20_all_domains(date=TARGET_DATE)

        async with get_db_context() as db:
            rows = (
                await db.execute(
                    text(
                        """
                        SELECT domain_id, daily_rank, score_date::text, title,
                               round(p1_raw_score::numeric, 4), round(p2_raw_score::numeric, 4),
                               round(final_rank_score::numeric, 4)
                        FROM articles WHERE is_top20 = true
                        ORDER BY domain_id, daily_rank
                        """
                    )
                )
            ).all()
        # 快照落盘: 下一轮会把 is_top20 重置, 只存内存就看不到上一轮了
        snap = BACKEND / "scripts" / f"_top20_{label.split('(')[0]}.json"
        snap.write_text(
            json.dumps(
                [[float(v) if hasattr(v, "__float__") and not isinstance(v, str) else v
                  for v in r] for r in rows],
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        scored = (
            await get_db_context().__aenter__()
        ) if False else None
        async with get_db_context() as db:
            n_p2 = (
                await db.execute(
                    text(
                        "SELECT count(*) FROM articles WHERE p2_raw_score IS NOT NULL"
                    )
                )
            ).scalar_one()
            n_final = (
                await db.execute(
                    text(
                        "SELECT count(*) FROM articles WHERE final_rank_score IS NOT NULL"
                    )
                )
            ).scalar_one()
        print(f"  [{label}] Top20 共 {len(rows)} 篇; 有 p2 = {n_p2}, 有最终分 = {n_final} -> {snap.name}")
        return rows


    old_rows = await run_pipeline("旧逻辑(无日期窗口)", use_date_window=False)
    new_rows = await run_pipeline("新逻辑(带日期窗口)", use_date_window=True)

    def _key(rows):
        return {(r[0], r[3]) for r in rows}

    old_k, new_k = _key(old_rows), _key(new_rows)
    old_dates = {}
    new_dates = {}
    for r in old_rows:
        old_dates[r[2]] = old_dates.get(r[2], 0) + 1
    for r in new_rows:
        new_dates[r[2]] = new_dates.get(r[2], 0) + 1

    print()
    print("=" * 78)
    print(f"  目标评分日 = {TARGET_DATE}")
    print("=" * 78)
    print(f"  {'版本':<22}{'Top20 篇数':>11}   score_date 分布")
    print(f"  {'旧逻辑':<22}{len(old_rows):>11}   {old_dates}")
    print(f"  {'新逻辑':<22}{len(new_rows):>11}   {new_dates}")
    print()
    print(f"  重合的文章 (domain, title 同时出现): {len(old_k & new_k)}")
    print(f"  仅旧逻辑有 (新逻辑里被替换掉)      : {len(old_k - new_k)}")
    print(f"  仅新逻辑有 (新逻辑新增进来的)      : {len(new_k - old_k)}")
    print()

    print("  逐篇对照 (按 domain + daily_rank):")
    print(f"  {'domain':<8}{'旧 rank':>8}{'旧标题':<34}{'新 rank':>8}{'新标题':<34}")
    old_by_dom: dict[int, list] = {}
    new_by_dom: dict[int, list] = {}
    for r in old_rows:
        old_by_dom.setdefault(r[0], []).append(r)
    for r in new_rows:
        new_by_dom.setdefault(r[0], []).append(r)
    for did in sorted(set(old_by_dom) | set(new_by_dom)):
        o = old_by_dom.get(did, [])
        n = new_by_dom.get(did, [])
        for i in range(max(len(o), len(n))):
            ot = f"#{o[i][1]} {o[i][3][:30]}" if i < len(o) else "-"
            nt = f"#{n[i][1]} {n[i][3][:30]}" if i < len(n) else "-"
            mark = "  " if (i < len(o) and i < len(n) and o[i][3] == n[i][3]) else "≠ "
            print(f"  {did:<8}{ot:<34}{mark}{nt:<34}")


if __name__ == "__main__":
    asyncio.run(main())
