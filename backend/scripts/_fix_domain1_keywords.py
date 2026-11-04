"""改域 1 关键词表 + 列出受影响的活跃信源（可 --apply 写库）。"""
import asyncio
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text as sql_text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

DOMAIN_ID = 1

# 删掉 "AI"（泛词，会放行泛 AI 站点），补三个精确的地产+AI 词兜住真相关内容
ADD = {"AIOT": 0.9, "智慧工地": 0.8, "智能建造": 0.8}
REMOVE = ("AI",)

# 被 "AI" 这个泛词放进来的纯 AI 信源 —— 与房地产科技无关，停用（软停用，可恢复）
OFF_TOPIC_SOURCES = (140, 3175, 3530, 3532, 3537, 3539)

P2_STATS = """
    SELECT count(*) FILTER (WHERE p2_raw_score IS NOT NULL) AS with_p2,
           count(*) AS total,
           count(*) FILTER (WHERE p1_relevance_score IS NOT NULL) AS with_p1
    FROM articles
    WHERE domain_id = 1 AND is_deleted = false
"""

ACTIVE_AI_SOURCES = """
    SELECT s.id, s.name, s.url,
           (SELECT count(*) FROM articles a WHERE a.source_id = s.id AND a.is_deleted = false)
    FROM sources s
    WHERE s.domain_id = 1 AND s.is_active
      AND (lower(s.name) LIKE '%ai%' OR lower(s.url) LIKE '%ai%'
           OR lower(s.name) LIKE '%人工智能%' OR lower(s.name) LIKE '%智能%')
    ORDER BY s.id
"""

SAMPLES = """
    SELECT a.title FROM articles a
    WHERE a.source_id = :sid AND a.is_deleted = false
    ORDER BY a.id DESC LIMIT 3
"""


async def main() -> None:
    apply = "--apply" in sys.argv
    async with get_db_context() as db:
        row = (
            await db.execute(
                sql_text("SELECT keywords FROM domains WHERE id = :i"),
                {"i": DOMAIN_ID},
            )
        ).first()
        kw = dict(row[0] or {})
        print("=== 词表变化 ===")
        for k in REMOVE:
            if k in kw:
                print(f"  删除: {k} = {kw[k]}")
                kw.pop(k)
        for k, v in ADD.items():
            if k in kw:
                print(f"  已存在: {k} = {kw[k]}")
            else:
                print(f"  新增: {k} = {v}")
                kw[k] = v
        print(f"\n改后: {json.dumps(kw, ensure_ascii=False)}")

        srcs = (await db.execute(sql_text(ACTIVE_AI_SOURCES))).all()
        print(f"\n=== 域 1 里仍启用、名字/URL 含 ai/智能 的信源（{len(srcs)}） ===")
        for s in srcs:
            samples = (
                await db.execute(sql_text(SAMPLES), {"sid": s[0]})
            ).scalars().all()
            print(f"  [{s[0]}] arts={s[3]}  {s[1][:52]}")
            print(f"        {s[2][:78]}")
            for t in samples:
                print(f"        · {t[:66]}")

        p2 = (await db.execute(sql_text(P2_STATS))).first()
        print(
            f"\n=== 域 1 评分现状：有 p2(LLM精排) {p2[0]} / 有 p1 {p2[2]} / 共 {p2[1]} ==="
        )

        if apply:
            await db.execute(
                sql_text(
                    "UPDATE domains SET keywords = CAST(:kw AS jsonb), "
                    "updated_at = now() WHERE id = :i"
                ),
                {"kw": json.dumps(kw, ensure_ascii=False), "i": DOMAIN_ID},
            )
            # 域中心向量是用「域名+描述+关键词名」生成的，词表变了它就得重建
            # （generate_domain_center_embedding 遇到已有向量会跳过）
            await db.execute(
                sql_text(
                    "UPDATE domains SET embedding = NULL, updated_at = now() "
                    "WHERE id = :i"
                ),
                {"i": DOMAIN_ID},
            )
            for sid in OFF_TOPIC_SOURCES:
                await db.execute(
                    sql_text(
                        "UPDATE sources SET is_active = false, status = 'inactive', "
                        "updated_at = now() WHERE id = :i"
                    ),
                    {"i": sid},
                )
            await db.commit()
            print(
                f"\n已写库：词表更新 + 域中心向量已清空（待重建）"
                f" + 停用 {len(OFF_TOPIC_SOURCES)} 个纯 AI 信源"
            )


asyncio.run(main())
