"""列出所有域的语义过滤配置（只读）。

用于评估"过滤对所有聚合路径生效"的影响面。
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select  # noqa: E402

from app.db.base import get_db_context  # noqa: E402
from app.models.domain import Domain  # noqa: E402


async def main() -> None:
    async with get_db_context() as db:
        rows = (
            await db.execute(
                select(Domain.id, Domain.name, Domain.status, Domain.semantic_config)
            )
        ).all()
    for did, name, status, cfg in rows:
        cfg = cfg or {}
        rg = cfg.get("required_groups") or {}
        og = cfg.get("off_topic_groups") or {}
        tg = cfg.get("title_exclude_groups") or {}
        print(
            f"id={did:<3} {name[:22]:<22} status={status:<8} "
            f"required={list(rg)} off_topic={list(og)} title_exclude={list(tg)}"
        )
        if rg or og or tg:
            print(f"     required: {json.dumps(rg, ensure_ascii=False)[:200]}")
            print(f"     off_topic: {json.dumps(og, ensure_ascii=False)[:200]}")


asyncio.run(main())
