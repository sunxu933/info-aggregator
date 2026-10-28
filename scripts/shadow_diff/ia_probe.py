"""能力探针 —— 对胖版(瘦身+修复前)与瘦版(当前)执行同一段代码,产出可比对的 JSON。

设计要点:
  * 探针本身**只调用两个版本都公开存在的任务入口**
    (`app.tasks.scoring_tasks.score_stage1_task / score_stage2_task /
     aggregate_scores_task / generate_top20_task`),不依赖任一版本的内部结构,
    因此它对"瘦身前/瘦身后"是中立的裁判。
  * 两版跑**同一批真实文章**:正文取自主库中真正走过 Stage 2 的记录,
    而不是合成文本 —— 合成文本走不到真实的 LLM 响应解析路径。
  * 两次 seed 产生的 article_id 必然不同,比对一律按 **seed 序号** 对齐,
    而不是按 id。

用法:
    PROBE_BACKEND=<worktree>/backend python ia_probe.py <out.json>

环境变量(两次运行必须完全一致):
    DATABASE_URL, REDIS_URL, CELERY_BROKER_URL, CELERY_RESULT_BACKEND,
    RATE_LIMIT_STORAGE_URL
    PROBE_MAIN_DSN  —— 主库 DSN,用于取真实文章样本(默认本机主库)
"""
import asyncio
import contextlib
import json
import os
import sys
from datetime import datetime

with contextlib.suppress(Exception):
    sys.stdout.reconfigure(encoding="utf-8")

BACKEND = os.environ["PROBE_BACKEND"]
sys.path.insert(0, BACKEND)

import asyncpg  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

SEED_DATE = "2026-10-28"
N_ARTICLES = 10
MAIN_DSN = os.environ.get(
    "PROBE_MAIN_DSN",
    "postgresql://postgres:postgres@localhost:5433/info_aggregator",
)


def _dsn() -> str:
    return (
        os.environ["DATABASE_URL"]
        .replace("postgresql+asyncpg://", "postgresql://")
    )


async def _real_articles() -> list[dict]:
    """取输入样本。

    两种来源:
      * PROBE_SAMPLE_FILE 指向的**冻结样本**(优先)—— 跨轮次必须用同一份,
        否则主库新增文章会改变"最新 10 篇",实验立刻失去可比性。
      * 否则从主库实时取最新 10 篇(仅用于首次生成冻结样本)。
    """
    sample_file = os.environ.get("PROBE_SAMPLE_FILE")
    if sample_file:
        with open(sample_file, encoding="utf-8") as f:
            rows = json.load(f)
        # 冻结样本里 published_at 是字符串,ORM 需要 datetime
        for r in rows:
            if isinstance(r.get("published_at"), str):
                r["published_at"] = datetime.fromisoformat(r["published_at"])
        return rows

    c = await asyncpg.connect(MAIN_DSN, timeout=15)
    try:
        rows = await c.fetch(
            """
            SELECT title, url, content, excerpt, word_count, language, published_at,
                   author
            FROM articles
            WHERE p2_raw_score IS NOT NULL AND content IS NOT NULL
                  AND length(content) > 300
            ORDER BY id DESC
            LIMIT $1
            """,
            N_ARTICLES,
        )
        out = [dict(r) for r in rows]
    finally:
        await c.close()

    dump = os.environ.get("PROBE_DUMP_SAMPLE")
    if dump:
        with open(dump, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2, default=str)
        print(f"dumped frozen sample -> {dump}")
    return out


async def seed() -> dict:
    """建领域 + 一批确定性文章,返回其 id(顺序即 seed 序号)。"""
    from app.db.base import async_session_maker
    from app.models.article import Article
    from app.models.domain import Domain
    from app.models.source import Source
    from app.models.user import User

    real = await _real_articles()
    if not real:
        raise RuntimeError("no real articles available to seed from")

    async with async_session_maker() as db:
        # 清掉上一轮探针数据
        await db.execute(text("DELETE FROM articles WHERE title LIKE 'PROBE-%'"))
        await db.execute(text("DELETE FROM sources WHERE name LIKE 'PROBE-src-%'"))
        await db.execute(text("DELETE FROM domains WHERE name LIKE 'PROBE-%'"))
        await db.commit()

        user = await db.scalar(select(User).where(User.username == "probeuser"))
        if user is None:
            user = User(
                username="probeuser",
                email="probe@example.com",
                password_hash="x",
                role="admin",
            )
            db.add(user)
            await db.flush()

        domain = Domain(
            name="PROBE-domain",
            description="shadow differential probe",
            keywords={"人工智能": 1.0, "大模型": 0.9, "智能体": 0.8},
            status="active",
            user_id=user.id,
        )
        db.add(domain)
        await db.flush()

        source = Source(
            name="PROBE-src-1",
            url="https://probe.example.com/",
            rss_url="https://probe.example.com/feed.xml",
            source_type="rss",
            domain_id=domain.id,
            status="active",
            user_id=user.id,
        )
        db.add(source)
        await db.flush()

        # 两版拿到完全相同的 10 篇真实内容
        ids = []
        for i, r in enumerate(real):
            art = Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"PROBE-{i}-{r['title']}",
                url=f"https://probe.example.com/a/{i}",
                content=r["content"],
                excerpt=r["excerpt"],
                author=r["author"],
                word_count=r["word_count"],
                language=r["language"],
                published_at=r["published_at"],
                fetched_at=datetime.utcnow(),
                processing_status="pending",
            )
            db.add(art)
            await db.flush()
            ids.append(art.id)
        await db.commit()
        return {
            "domain_id": domain.id,
            "source_id": source.id,
            "article_ids": ids,
            "real_titles": [r["title"][:70] for r in real],
        }


async def snapshot(domain_id: int, article_ids: list[int]) -> dict:
    """回读分数列与 Top20 选集。"""
    c = await asyncpg.connect(_dsn(), timeout=15)
    try:
        rows = await c.fetch(
            """
            SELECT id, p1_relevance_score, p1_timeliness_score, p1_importance_score,
                   p1_raw_score, p2_depth_score, p2_uniqueness_score, p2_raw_score,
                   final_rank_score, final_rank_percentile, processing_status,
                   is_top20, daily_rank
            FROM articles WHERE id = ANY($1::bigint[]) ORDER BY id
            """,
            article_ids,
        )
        per_article = {r["id"]: dict(r) for r in rows}
        top20 = await c.fetch(
            """
            SELECT id, daily_rank, final_rank_score
            FROM articles
            WHERE domain_id = $1 AND is_top20 = TRUE
            ORDER BY daily_rank
            """,
            domain_id,
        )
        counts = await c.fetchrow(
            """
            SELECT count(*) FILTER (WHERE p1_raw_score IS NOT NULL) AS p1,
                   count(*) FILTER (WHERE p2_raw_score IS NOT NULL) AS p2,
                   count(*) FILTER (WHERE final_rank_score IS NOT NULL) AS final,
                   count(*) FILTER (WHERE is_top20) AS top20
            FROM articles WHERE domain_id = $1
            """,
            domain_id,
        )
        return {
            "per_article": per_article,
            "top20_ids": [r["id"] for r in top20],
            "top20": [dict(r) for r in top20],
            "counts": dict(counts),
        }
    finally:
        await c.close()


async def run_dedup_probe() -> dict:
    """给四层去重器喂一批**已知含重复**的输入,看它保留了几条。

    这是整个差分里最关键的一项:胖版在 Redis 不可用时会把整批文章静默丢弃
    (kept=0),瘦版修复后能正确保留 (kept=3)。
    """
    from app.services.content_fetcher.deduplicator.cross_source_dedup import (
        CrossSourceDeduplicator,
    )
    from app.services.content_fetcher.models import ArticleData

    def _mk(i, title, content, url):
        return ArticleData(
            source_id=1, domain_id=1, title=title, url=url,
            content=content, excerpt=content[:80], author=None,
            published_at=datetime.utcnow(),
        )

    body = "完全相同的正文内容，用于验证内容哈希去重层是否生效。" * 20
    batch = [
        _mk(0, "重复标题", body, "https://probe.example.com/dup-a"),
        _mk(1, "重复标题", body, "https://probe.example.com/dup-b"),   # 同内容,异 URL
        _mk(2, "重复标题", body, "https://probe.example.com/dup-c"),   # 同内容,异 URL
        _mk(3, "唯一标题甲", "唯一正文甲。" * 20, "https://probe.example.com/u-a"),
        _mk(4, "唯一标题乙", "唯一正文乙。" * 20, "https://probe.example.com/u-b"),
    ]
    dedup = CrossSourceDeduplicator(redis_client=None)
    try:
        kept = await dedup.deduplicate_articles(batch)
        return {
            "input": len(batch),
            "kept": len(kept),
            "kept_titles": sorted(a.title for a in kept),
        }
    except Exception as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}


def main() -> None:
    out_path = sys.argv[1]
    result: dict = {"version": None, "errors": []}

    import importlib.util

    from app.core.config import settings
    from app.tasks import scoring_tasks as st

    # 版本指纹:用于证明跑的是哪一份代码
    result["version"] = {
        "has_dead_scoring_pipeline": importlib.util.find_spec(
            "app.services.scoring.pipeline"
        ) is not None,
        "llm_client_base_has_post_chat": hasattr(
            __import__("app.services.llm_scoring.base", fromlist=["x"]),
            "_post_chat",
        ),
        "app_env": settings.app_env,
        "debug": settings.debug,
        "scoring_daily_limit": settings.scoring_daily_limit,
        "database": settings.database_url.rsplit("/", 1)[-1],
        "redis": settings.redis_url,
    }

    async def _all():
        seeded = await seed()
        did = seeded["domain_id"]
        aids = seeded["article_ids"]

        # --- 阶段一(确定性) ---
        try:
            r1 = st.score_stage1_task(domain_id=did, date=SEED_DATE)
            result["stage1"] = {k: v for k, v in r1.items() if k != "articles"}
        except Exception as exc:
            result["errors"].append(f"stage1: {type(exc).__name__}: {exc}")

        # --- 阶段二(LLM) ---
        try:
            r2 = st.score_stage2_task(domain_id=did, date=SEED_DATE, candidate_count=20)
            result["stage2"] = {k: v for k, v in r2.items() if k != "articles"}
        except Exception as exc:
            result["errors"].append(f"stage2: {type(exc).__name__}: {exc}")

        # --- 阶段三:聚合 + Top20 ---
        try:
            st.aggregate_scores_task(domain_id=did, date=SEED_DATE)
        except Exception as exc:
            result["errors"].append(f"aggregate: {type(exc).__name__}: {exc}")
        try:
            st.generate_top20_task(domain_id=did, date=SEED_DATE)
        except Exception as exc:
            result["errors"].append(f"top20: {type(exc).__name__}: {exc}")

        result["snapshot"] = await snapshot(did, aids)
        result["dedup"] = await run_dedup_probe()
        result["seeded"] = seeded

    asyncio.run(_all())

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2, default=str)
    print("wrote", out_path)
    print("counts:", result.get("snapshot", {}).get("counts"))
    print("dedup:", result.get("dedup"))


if __name__ == "__main__":
    main()
