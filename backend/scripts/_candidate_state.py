"""One-off: candidate-pool state for the QualityValidator wiring task.

Answers: how many discoveries exist per (domain, method), how many were
actually quality-assessed (quality_estimate NOT NULL), and how many clear
the promote gate (confidence >= 0.6).
"""
import asyncio
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import engine  # noqa: E402


async def main() -> None:
    async with engine.connect() as c:
        print("== 按 domain/method 的候选池状态 ==")
        print(
            "domain | method | validated | promoted | n | has_quality | "
            "has_conf | min_conf | max_conf | conf>=0.6"
        )
        r = await c.execute(
            text(
                """
                SELECT d.domain_id, d.discovery_method, d.is_validated,
                       d.is_promoted, count(*),
                       count(d.quality_estimate), count(d.confidence),
                       round(min(d.confidence)::numeric, 3),
                       round(max(d.confidence)::numeric, 3),
                       count(*) FILTER (WHERE d.confidence >= 0.6)
                FROM source_discoveries d
                GROUP BY 1, 2, 3, 4
                ORDER BY 5 DESC
                """
            )
        )
        for row in r:
            print(" | ".join("-" if x is None else str(x) for x in row))

        print()
        print("== 总量 ==")
        r = await c.execute(
            text(
                """
                SELECT count(*) AS total,
                       count(*) FILTER (WHERE is_validated) AS validated,
                       count(*) FILTER (WHERE is_promoted) AS promoted,
                       count(quality_estimate) AS has_quality,
                       count(*) FILTER (WHERE confidence >= 0.6) AS ready,
                       count(*) FILTER (WHERE is_validated AND NOT is_promoted
                          AND confidence >= 0.6) AS ready_unpromoted
                FROM source_discoveries
                """
            )
        )
        row = r.first()
        print(
            f"total={row[0]} validated={row[1]} promoted={row[2]} "
            f"has_quality={row[3]} conf>=0.6={row[4]} ready_unpromoted={row[5]}"
        )

        print()
        print("== domains 表 ==")
        r = await c.execute(
            text(
                "SELECT id, name, status, keywords FROM domains ORDER BY id"
            )
        )
        for row in r:
            print(f"  id={row[0]} name={row[1]} status={row[2]} keywords={row[3]}")

        print()
        print("== is_promoted=False 但 is_validated=True 的（存量孤儿） ==")
        r = await c.execute(
            text(
                """
                SELECT discovery_method, count(*),
                       count(quality_estimate)
                FROM source_discoveries
                WHERE is_validated AND NOT is_promoted
                GROUP BY 1 ORDER BY 2 DESC
                """
            )
        )
        for row in r:
            print(f"  {row[0]:<22} n={row[1]} has_quality={row[2]}")


asyncio.run(main())
