"""调整政策域信源：JS 反爬源开 Playwright，robots 禁止的源移除。

背景（2026-11-01 实测）
---------------------
- 天津市住建委-房地产市场管理公示 返回的是 JS 质询页
  ("Please enable JavaScript and refresh the page")，纯 HTTP 抓到的
  页面里 0 个 <a>。需要 Playwright 渲染。
- 中国人民银行 robots.txt 禁止抓取（robots can_fetch=False），
  **遵守 robots，不绕过** —— 该源从政策域移除。

本脚本幂等。软删除（status='deleted' + is_active=false），保留数据可追溯。
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402

# 需要 Playwright 渲染的源（JS 反爬）
PLAYWRIGHT_SOURCES = [
    ("天津市住建委-房地产市场管理公示", "https://zfcxjs.tj.gov.cn/xxgk_70/fdcscglgsgg/"),
]

# robots.txt 禁止抓取 -> 移除
ROBOTS_BLOCKED_SOURCES = [
    ("中国人民银行-沟通交流", "http://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html"),
]

# 媒体**首页**源：内容与房地产政策无关（实测证券时报 91 篇、每经 14 篇
# 全是股市/财经新闻；证券时报还一条日期都取不到 —— 首页新闻流的日期不在
# 链接旁边）。作为"政策新政"的信源，噪音远大于价值。Phase 2 换成
# 中房网/克而瑞这类地产垂直频道的栏目页。
NOISY_MEDIA_SOURCES = [
    ("证券时报", "https://www.stcn.com/"),
    ("每日经济新闻", "https://www.nbd.com.cn/"),
]


async def main() -> None:
    async with engine.begin() as conn:
        for name, url in PLAYWRIGHT_SOURCES:
            await conn.execute(
                text(
                    """
                    UPDATE sources
                    SET discovery_metadata = jsonb_set(
                            COALESCE(discovery_metadata::jsonb, '{}'::jsonb),
                            '{use_playwright}', 'true'::jsonb
                        )::json,
                        updated_at = now()
                    WHERE url = :url
                    """
                ),
                {"url": url},
            )
            row = (
                await conn.execute(
                    text("SELECT id, discovery_metadata FROM sources WHERE url = :url"),
                    {"url": url},
                )
            ).first()
            print(f"[playwright] {name} id={row[0] if row else '?'} metadata={row[1] if row else '?'}")

        for name, url in ROBOTS_BLOCKED_SOURCES:
            await conn.execute(
                text(
                    """
                    UPDATE sources
                    SET status = 'deleted',
                        is_active = false,
                        updated_at = now()
                    WHERE url = :url
                    """
                ),
                {"url": url},
            )
            print(f"[robots-blocked] {name} 已软删除（status=deleted, is_active=false）")

        for name, url in NOISY_MEDIA_SOURCES:
            await conn.execute(
                text(
                    """
                    UPDATE sources
                    SET status = 'deleted',
                        is_active = false,
                        updated_at = now()
                    WHERE url = :url
                    """
                ),
                {"url": url},
            )
            print(f"[noisy-media] {name} 已软删除（首页源，噪音大于价值）")

        # 汇总
        rows = (
            await conn.execute(
                text(
                    """
                    SELECT id, name, status, is_active, discovery_metadata
                    FROM sources
                    WHERE domain_id = (SELECT id FROM domains WHERE name = '房地产政策')
                    ORDER BY id
                    """
                )
            )
        ).all()
        print(f"\n政策域信源 {len(rows)} 个：")
        for r in rows:
            flag = "x" if (r[2] == "deleted" or not r[3]) else "o"
            print(f"  [{flag}] {r[0]:>5} {r[1]:<28} {r[2]:<8} {r[4] or ''}")


if __name__ == "__main__":
    asyncio.run(main())
