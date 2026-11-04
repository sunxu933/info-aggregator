"""收尾：加南京源并真实抓取，停用抓不到的源，打印政策域最终榜单。"""
import asyncio
import os
import sys
from pathlib import Path

os.environ["CELERY_WORKER"] = "1"
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select, text as sql_text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.article import Article  # noqa: E402
from app.models.domain import Domain  # noqa: E402
from app.models.source import Source  # noqa: E402
from app.tasks.fetch_tasks import _fetch_source_async  # noqa: E402

# 抓不到的两个源：成都两个栏目都被 WAF 412 挡；郑州 public.zhengzhou.gov.cn
# 的 robots.txt 是 Disallow: /（全站禁止）。按规矩不绕过 robots，只能停用。
DEACTIVATE = {
    3577: "成都 WAF 412",
    3584: "郑州 public 站 robots 全站禁止",
    3585: "成都 WAF 412",
}

NJ = (
    "南京市住房保障和房产局-政策文件",
    "https://fcj.nanjing.gov.cn/njszfbzhfcj/",
)

TOP_Q = """
    SELECT a.daily_rank, a.title, a.published_at, a.doc_type, a.doc_region,
           a.doc_number, a.doc_issuing_authority, s.name
    FROM articles a JOIN sources s ON s.id = a.source_id
    WHERE a.domain_id = 23 AND a.is_top20 AND a.is_deleted = false
    ORDER BY a.daily_rank
"""

CITY_Q = """
    SELECT s.name, count(*), count(*) FILTER (WHERE a.published_at IS NOT NULL),
           max(a.published_at)
    FROM articles a JOIN sources s ON s.id = a.source_id
    WHERE a.domain_id = 23 AND a.is_deleted = false AND s.is_active
    GROUP BY s.name ORDER BY count(*) DESC
"""


async def main() -> None:
    async with get_db_context() as db:
        dom = (
            await db.execute(select(Domain.id).where(Domain.name == "房地产政策"))
        ).scalar()
        for sid, reason in DEACTIVATE.items():
            src = (
                await db.execute(select(Source).where(Source.id == sid))
            ).scalar_one_or_none()
            if src is None:
                continue
            src.is_active = False
            src.status = "inactive"
            meta = dict(src.discovery_metadata or {})
            meta["disabled_reason"] = reason
            src.discovery_metadata = meta
            print(f"停用 [{sid}] {src.name} —— {reason}")

        name, url = NJ
        sid = (
            await db.execute(select(Source.id).where(Source.url == url))
        ).scalar()
        if sid is None:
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
            sid = src.id
            print(f"新建 {name} id={sid}")
        else:
            print(f"已存在 {name} id={sid}")
        await db.commit()

    print("\n=== 南京真实抓取 ===")
    res = await _fetch_source_async(sid)
    print(
        f"  found={res.get('articles_found')} added={res.get('articles_added')} "
        f"{'' if res.get('success') else res.get('error')}"
    )

    async with get_db_context() as db:
        rows = (await db.execute(sql_text(TOP_Q))).all()
        cities = (await db.execute(sql_text(CITY_Q))).all()
        sample = (
            await db.execute(
                select(Article.title, Source.name)
                .join(Source, Source.id == Article.source_id)
                .where(Source.id == sid)
                .order_by(Article.id.desc())
                .limit(8)
            )
        ).all()

    if sample:
        print("\n=== 南京入库样本 ===")
        for t, s in sample:
            print(f"  {str(t)[:66]}")

    print("\n=== 政策域 Top20 ===")
    for r in rows:
        pub = r[2].strftime("%m-%d") if r[2] else "无日期"
        print(f"{r[0]:>2}. [{pub}] {r[1][:54]}")
        bits = " | ".join(
            f"{k}={v}"
            for k, v in (
                ("文种", r[3]), ("地区", r[4]), ("文号", r[5]), ("机构", r[6])
            )
            if v
        )
        if bits:
            print(f"      {bits}")

    print("\n=== 各源产出（启用源） ===")
    for c in cities:
        last = c[3].strftime("%m-%d") if c[3] else "无"
        print(f"  {c[1]:>4} 篇（有日期 {c[2]:>3}）最新 {last}  {c[0][:40]}")


asyncio.run(main())
