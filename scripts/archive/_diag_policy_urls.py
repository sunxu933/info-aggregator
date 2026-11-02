"""诊断：政策域"栏目页噪音"文章的 URL 特征。"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402

SAMPLES = [
    "欢迎访问深圳市住房和建设局网站",
    "法律声明",
    "规范性文件",
    "2026年",
    "房屋征收拆迁",
    "经适房上市出售承诺书查询",
    "市住房城乡建设委 市发展改革委",
    "天津市住房和城乡建设委员会_复制",
]


async def main() -> None:
    async with engine.connect() as conn:
        dom = (
            await conn.execute(
                text("SELECT id FROM domains WHERE name = '房地产政策'")
            )
        ).scalar()
        rows = (
            await conn.execute(
                text(
                    "SELECT id, title, url, word_count FROM articles "
                    "WHERE domain_id = :d AND is_deleted = false"
                ),
                {"d": dom},
            )
        ).all()

    by_title = {r[1]: r for r in rows}

    print("=== 目标噪音样本 ===")
    for s in SAMPLES:
        r = by_title.get(s)
        if r:
            print(f"  [{r[0]}] wc={r[3]:>4} {s[:34]}\n        {r[2]}")

    print("\n=== 真政策样本（对照）===")
    for r in rows:
        t = r[1] or ""
        if "关于" in t and "通知" in t:
            print(f"  [{r[0]}] wc={r[3]:>4} {t[:40]}\n        {r[2]}")
            if r[0] > 11700:
                break


if __name__ == "__main__":
    asyncio.run(main())
