"""把候选政策源建进政策域并跑真实抓取，验证哪些真的能出文章。

用法: python -u scripts/_add_policy_sources.py [--dry-run]
"""
import asyncio
import os
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.models.source import Source  # noqa: E402
from app.tasks.fetch_tasks import _fetch_source_async  # noqa: E402

POLICY_DOMAIN = "房地产政策"

# (显示名, 城市, URL)
CANDIDATES = [
    ("成都市住建局-行政规范性文件", "成都",
     "https://cdzj.chengdu.gov.cn/gkml/xzgfxwj/column-index-1.shtml"),
    ("杭州市房管局-政策文件及解读", "杭州",
     "https://fgj.hangzhou.gov.cn/col/col1229243528/index.html"),
    ("杭州市城乡建设委员会-行政规范性文件", "杭州",
     "https://cxjw.hangzhou.gov.cn/col/col1229486199"),
    ("武汉市住房和城市更新局-规范性文件", "武汉",
     "https://zgj.wuhan.gov.cn/xxgk"),
    ("武汉市住房和城市更新局-城市更新政策", "武汉",
     "https://zgj.wuhan.gov.cn/ztzl/wgshcsgx/"),
    ("苏州市住建局-政策法规", "苏州",
     "https://zfcjj.suzhou.gov.cn/szszjj/zcfg1/nav_list_zcfgfl.shtml"),
    ("西安市住建局-法规文件", "西安",
     "https://zjj.xa.gov.cn/zw/zfxxgkml/fgwj/1.html"),
]


async def main() -> None:
    dry = "--dry-run" in sys.argv
    async with get_db_context() as db:
        dom = (
            await db.execute(select(Domain.id).where(Domain.name == POLICY_DOMAIN))
        ).scalar()
        if dom is None:
            print("政策域不存在")
            return
        created: list[int] = []
        for name, city, url in CANDIDATES:
            exists = (
                await db.execute(select(Source.id).where(Source.url == url))
            ).scalar()
            if exists:
                print(f"已存在: {name} (id={exists})")
                created.append(exists)
                continue
            if dry:
                print(f"[dry] 将新建: {name}")
                continue
            src = Source(
                domain_id=dom,
                name=name,
                url=url,
                source_type="web",
                fetch_strategy="web_scrape",
                fetch_interval_minutes=60,
                status="active",
                is_active=True,
                discovery_method="manual",
                discovery_confidence=0.8,
            )
            db.add(src)
            await db.flush()
            created.append(src.id)
            print(f"新建: {name} (id={src.id})")
        if not dry:
            await db.commit()

    if dry:
        return

    print("\n=== 真实抓取（生产路径） ===")
    ok = []
    for (name, city, url), sid in zip(CANDIDATES, created, strict=False):
        try:
            res = await _fetch_source_async(sid)
        except Exception as exc:
            print(f"[ERR] {name:<32} {type(exc).__name__}: {exc}"[:140])
            continue
        found = res.get("articles_found", 0)
        added = res.get("articles_added", 0)
        success = res.get("success")
        flag = "OK  " if success and added > 0 else ("WARN" if success else "FAIL")
        print(
            f"[{flag}] {name:<32} found={found:>3} added={added:>3} "
            f"{('' if success else str(res.get('error'))[:60])}"
        )
        if added > 0:
            ok.append((name, city, url, sid))

    print("\n=== 可用源 ===")
    for name, city, url, sid in ok:
        print(f"  {name} ({city}) id={sid}")

    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(Article.title, Source.name, Article.published_at)
                .join(Source, Source.id == Article.source_id)
                .where(Source.id.in_([s[3] for s in ok]))
                .order_by(Article.id.desc())
                .limit(20)
            )
        ).all()
    print("\n=== 新入库样本 ===")
    for t, s, p in rows:
        print(f"  [{s[:16]:<16}] {str(t)[:62]}")


asyncio.run(main())
