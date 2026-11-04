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

# admin（username=admin）持有全部域。用户作用域按 ``sources.user_id`` 过滤
# —— 新源**必须**挂到同一个 user_id，否则它的文章对所有用户都不可见
# （user_id 为 NULL = 谁都看不到）。这个坑踩过一次：40 个源留空，
# 292 篇文章用户看不到，其中政策域 113 篇。
ADMIN_USER_ID = "e8dcfbc6-e575-45b4-85c1-696528a091b7"

# (显示名, 城市, URL)
#
# 成都/郑州的**市级**渠道都抓不到：
# - 成都市住建局 cdzj.chengdu.gov.cn 与成都市政府主站 www.chengdu.gov.cn
#   共用一套 WAF，纯 HTTP 一律 412（playwright 也拿不到，页面在跳转）。
# - 郑州市房管局所在的 public.zhengzhou.gov.cn 与主站 www.zhengzhou.gov.cn
#   的 robots.txt 都是 Disallow: /（全站禁止）。
#
# 所以改走**省级住建厅**渠道 —— 省级文件同样约束本地市场（四川的规范性
# 文件对成都有效，河南的对郑州有效），且这两个站点 robots 不禁止。
#
# 注意：省级源的地区维度由文章正文抽取得到（doc_region = 四川省/河南省），
# 源名本身就写明是哪个省厅 —— 不要在源上硬贴"城市"标签骗人。
CANDIDATES = [
    ("四川省住建厅-规范性文件", "四川省",
     "https://jst.sc.gov.cn/scjst/gfxwj/public_gfxwj.shtml"),
    ("四川省住建厅-文件通知", "四川省",
     "https://jst.sc.gov.cn/scjst/c101428/article_list.shtml"),
    ("河南省住建厅-规范性文件", "河南省",
     "https://hnjs.henan.gov.cn/xxgk/xxgkml/zcfg/gfxwj/"),
    ("河南省住建厅-政策解读", "河南省",
     "https://hnjs.henan.gov.cn/xxgk/zcjd/"),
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
                user_id=ADMIN_USER_ID,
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
