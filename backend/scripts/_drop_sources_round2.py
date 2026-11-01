"""One-off: second drop batch -- the off-topic sources that are still active.

The first batch removed the zombies. What remains active but off-topic is
26 sources, of which:

  * 20 produce nothing (齐鲁网 local-news sites, a forum, a sports portal);
  * 5 reached Top20 -- 正义网 (18 hits), 手机网易网 (6),
    english.www.gov.cn (4), 钦州产业园区 (1), 广东省工信厅 (1);
  * 1 was a false positive ("AIOT引领智慧建筑…的生活新篇章" is on-topic
    for 房产科技, the rule matched the word "生活") -- the rule was narrowed.

The 5 Top20 hitters are dropped too: they got on the list because the
relevance scorer could not tell on-topic from off-topic content, not
because their content was good. Removing them does not empty any Top20 --
every remaining source of that domain still produces stage-2 scored
articles, so the ranking is re-composed from on-topic material instead.

Run with --apply to execute; without it, only the plan is printed.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sqlalchemy import text  # noqa: E402

from _build_drop_list import classify  # noqa: E402
from app.db.base import get_db_context  # noqa: E402

BACKUP = Path(__file__).resolve().parent / "_dropped_sources_backup.json"


async def main() -> None:
    apply = "--apply" in sys.argv

    async with get_db_context() as db:
        q = text(
            """
            SELECT s.id, s.name, s.url, s.domain_id, d.name,
                   count(a.id) AS arts,
                   count(a.id) FILTER (WHERE a.is_top20) AS hits
            FROM sources s
            JOIN domains d ON d.id = s.domain_id
            LEFT JOIN articles a ON a.source_id = s.id
                AND a.fetched_at > now() - interval '30 days'
            WHERE s.is_active
            GROUP BY s.id, s.name, s.url, s.domain_id, d.name
            """
        )
        rows = (await db.execute(q)).all()

        targets = []
        for r in rows:
            cat = classify(r[1] or "", r[2] or "")
            if cat:
                targets.append({
                    "id": r[0], "name": r[1], "url": r[2], "domain_id": r[3],
                    "domain": r[4], "arts": r[5], "hits": r[6], "category": cat,
                })

        print("=" * 84)
        print(f"  第二批: 仍 active 的跑题信源 {len(targets)} 个")
        print("=" * 84)
        print(f"  {'域':<5}{'类别':<18}{'信源':<38}{'30天篇':>7}{'Top20':>7}")
        for t in sorted(targets, key=lambda x: (x["domain_id"], -x["hits"], -x["arts"])):
            print(
                f"  {t['domain_id']:<5}{t['category']:<18}{str(t['name'])[:36]:<38}"
                f"{t['arts']:>7}{t['hits']:>7}"
            )

        # pre-check: after the drop, does every domain still have Top20 material?
        # Use the most recent score_date that actually has scored articles --
        # the current UTC day is still being scored and would make every
        # domain look empty.
        print()
        print("=" * 84)
        print("  预检: 删掉之后每个域在'最近一个已打分日'是否还有带最终分的文章")
        print("=" * 84)
        ids = ",".join(str(t["id"]) for t in targets)
        for did, dname in (
            await db.execute(text("SELECT id, name FROM domains ORDER BY id"))
        ).all():
            q = text(
                f"""
                WITH day AS (
                    SELECT max(score_date) AS d FROM articles
                    WHERE domain_id = {did} AND final_rank_score IS NOT NULL
                )
                SELECT (SELECT d FROM day),
                       (SELECT count(*) FROM articles a, day
                         WHERE a.domain_id = {did} AND a.score_date = day.d),
                       (SELECT count(*) FROM articles a, day
                         WHERE a.domain_id = {did} AND a.score_date = day.d
                           AND a.final_rank_score IS NOT NULL),
                       (SELECT count(*) FROM articles a JOIN sources s ON s.id = a.source_id, day
                         WHERE a.domain_id = {did} AND a.score_date = day.d
                           AND a.final_rank_score IS NOT NULL AND s.is_active)
                """
            )
            r = (await db.execute(q)).one()
            day, total, with_final, keep = r
            print(
                f"  domain {did:<4}{str(dname)[:18]:<20} score_date={str(day)[:10]}"
                f"  当天 {total:>4} 篇, 带最终分 {with_final:>4}  -> 剔除后剩 {keep:>4} 篇"
                f"  {'(Top20 仍可产出)' if keep else '(Top20 会空!)'}"
            )

        if not apply:
            print("\n(加 --apply 才执行)")
            return

        # backup the current state of these rows
        old_backup = json.loads(BACKUP.read_text(encoding="utf-8")) if BACKUP.exists() else []
        q = text(
            f"""
            SELECT id, domain_id, name, url, rss_url, source_type, status, is_active,
                   consecutive_failures, last_crawl_at::text, last_fetch_at::text,
                   quality_score, discovery_method, user_id
            FROM sources WHERE id IN ({ids})
            """
        )
        res = await db.execute(q)
        cols = [c[0] for c in res.cursor.description]
        old_backup += [dict(zip(cols, row)) for row in res.all()]
        BACKUP.write_text(json.dumps(old_backup, ensure_ascii=False, indent=1, default=str),
                          encoding="utf-8")
        print(f"\n备份累计 {len(old_backup)} 行 -> {BACKUP.name}")

        q = text(
            f"""
            UPDATE sources SET is_active = false
            WHERE id IN ({ids}) AND is_active = true
            """
        )
        res = await db.execute(q)
        await db.commit()
        print(f"已停用 {res.rowcount} 个源")

        q = text(
            """
            SELECT count(*) FILTER (WHERE is_active) AS active,
                   count(*) FILTER (WHERE NOT is_active) AS inactive
            FROM sources
            """
        )
        r = (await db.execute(q)).one()
        print(f"信源池: active {r[0]} / inactive {r[1]}")


asyncio.run(main())
