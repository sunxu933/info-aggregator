"""One-off: build a reviewable "sources to drop" list per domain.

Two objective tiers plus one judgement tier, all printed with the rules
so the result can be checked rather than trusted:

  T1 ZOMBIE    -- consecutive_failures >= 3 AND no output in 30 days,
                  or never crawled and never produced anything.
  T2 OFF-TOPIC -- produced articles but never reached Top20, and the URL or
                  name matches a category that is unrelated to any tech
                  domain (lottery / sports / lifestyle / legal / local
                  government / forums / personal homepages).
  T3 KEEP      -- reached Top20, or top-quartile relevance inside its domain.
  T4 REVIEW    -- everything else.

Read-only: this never deletes anything.
"""
import asyncio
import json
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

# --- the off-topic category table (reviewable, printed with the output) ---
OFFTOPIC_RULES: list[tuple[str, list[str]]] = [
    ("彩票/博彩", ["caipiao", "lottery", "体彩", "足彩", "彩票", "大乐透", "双色球"]),
    ("体育赛事", ["sports.", "sports.sina", "体育", "nba", "足球", "cba", "赛事"]),
    ("生活时尚/美食", ["life.gmw", "life.", "生活频道", "时尚", "美食", "旅游", "星座",
                        "菜谱", "情感", "婚恋"]),
    ("法治/司法/检察", ["legal.", "法治", "检察", "法院", "司法", "jcy.gov.cn", "普法",
                        "jcrb.com", "正义网", "检察日报", "公安", "海关"]),
    ("地方政务/经信厅", [".gov.cn", "工信", "经信", "管委会", "政务", "政府",
                          "工业和信息化厅", "信息化厅", "发展改革", "应急管理",
                          "教育厅", "财政厅", "审批局"]),
    ("地方新闻门户", ["齐鲁网", "地方门户", "地市新闻", "民生频道"]),
    ("电商/消费促销", ["mall.", "shop.", "商城", "双十一", "618", "导购"]),
    ("论坛/个人主页", ["bbs.", "forum", "个人主页", "antirez", "thinger.io", "oneusefulthing"]),
    ("资讯聚合/通用门户", ["m.163.com/touch/story", "story?from", "toutiao", "sina.com.cn/roll"]),
]

RULES_TXT = "\n".join(
    f"    {name:<16} 匹配: {', '.join(keys)}" for name, keys in OFFTOPIC_RULES
)


def classify(name: str, url: str) -> str | None:
    blob = f"{name} {url}".lower()
    for cat, keys in OFFTOPIC_RULES:
        if any(k in blob for k in keys):
            return cat
    return None


async def main() -> None:
    async with get_db_context() as db:
        domains = (
            await db.execute(text("SELECT id, name FROM domains ORDER BY id"))
        ).all()

        print("=" * 88)
        print("  跑题类别判定规则")
        print("=" * 88)
        print(RULES_TXT)

        summary: list[dict] = []
        drop_rows: list[dict] = []
        keep_rows: list[dict] = []

        for did, dname in domains:
            # domain-level relevance quartile (for the KEEP rule)
            q = text(
                """
                SELECT percentile_cont(0.75) WITHIN GROUP (ORDER BY a.p1_relevance_score)
                FROM articles a JOIN sources s ON s.id = a.source_id
                WHERE s.domain_id = :d AND a.fetched_at > now() - interval '30 days'
                  AND a.p1_relevance_score IS NOT NULL
                """
            )
            p75 = (await db.execute(q, {"d": did})).scalar_one() or 0.0

            q = text(
                f"""
                SELECT s.id, s.name, s.url, s.status, s.is_active,
                       s.consecutive_failures, s.last_crawl_at::text,
                       count(a.id) AS arts,
                       round(avg(a.p1_relevance_score)::numeric, 3) AS avg_rel,
                       count(a.id) FILTER (WHERE a.is_top20) AS top20_hits
                FROM sources s
                LEFT JOIN articles a ON a.source_id = s.id
                    AND a.fetched_at > now() - interval '30 days'
                WHERE s.domain_id = {did}
                GROUP BY s.id, s.name, s.url, s.status, s.is_active,
                         s.consecutive_failures, s.last_crawl_at
                """
            )
            rows = (await db.execute(q)).all()

            buckets = {"A": 0, "B": 0, "C": 0, "D": 0}
            for r in rows:
                arts, avg_rel, top20_hits = r[7], r[8], r[9]
                rec = {
                    "domain_id": did,
                    "domain": dname,
                    "source_id": r[0],
                    "name": r[1],
                    "url": r[2],
                    "status": r[3],
                    "is_active": r[4],
                    "failures": r[5],
                    "last_crawl_at": r[6],
                    "articles_30d": arts,
                    "avg_relevance": avg_rel,
                    "top20_hits": top20_hits,
                }

                # 跑题类别是**硬标记**, 与分级独立 —— 一个源进过 Top20 只说明
                # "它曾经被选中", 而跑题源恰恰是因为打分区分不出才被选中的,
                # 所以"进过榜"不能当成保留理由。
                cat = classify(r[1] or "", r[2] or "")
                rec["offtopic_category"] = cat

                # A 级: 零风险必删 —— 连续失败且零产出, 或从未抓过
                if (r[5] or 0) >= 3 and not arts:
                    rec["tier"] = "A"
                    rec["reason"] = f"连续失败 {r[5]} 次且近30天零产出"
                elif not arts and not r[6]:
                    rec["tier"] = "A"
                    rec["reason"] = "从未抓取过"
                # B 级: 跑题但有产出 —— 需要人工确认
                elif cat and arts:
                    rec["tier"] = "B"
                    rec["reason"] = f"跑题类别: {cat}"
                # C 级: 有效源
                elif top20_hits:
                    rec["tier"] = "C"
                    rec["reason"] = f"进过 Top20 ({top20_hits} 次)"
                elif arts and avg_rel is not None and float(avg_rel) >= float(p75):
                    rec["tier"] = "C"
                    rec["reason"] = f"相关性 {avg_rel} 高于域内 p75 ({float(p75):.3f})"
                else:
                    rec["tier"] = "D"
                    rec["reason"] = "有产出但未命中 Top20, 类别无法判定"

                buckets[rec["tier"]] += 1
                if rec["tier"] in ("A", "B"):
                    drop_rows.append(rec)
                else:
                    keep_rows.append(rec)

            summary.append({"domain_id": did, "domain": dname, "p75": float(p75), **buckets})

        print()
        print("=" * 88)
        print("  各域分类汇总")
        print("=" * 88)
        print(f"  {'域':<5}{'名称':<20}{'信源':>6}{'A必删':>7}{'B待确认':>9}{'C有效':>7}{'D待定':>7}")
        for s in summary:
            total = s["A"] + s["B"] + s["C"] + s["D"]
            print(
                f"  {s['domain_id']:<5}{str(s['domain'])[:18]:<20}{total:>6}"
                f"{s['A']:>7}{s['B']:>9}{s['C']:>7}{s['D']:>7}"
            )

        # --- what the Top20 would look like if A+B were dropped ---
        print()
        print("=" * 88)
        print("  剔除 A+B 之后, Top20 的信源构成会变成什么样")
        print("=" * 88)
        for did, dname in domains:
            hit = [r for r in keep_rows if r["domain_id"] == did and r["top20_hits"]]
            dropped_hit = [
                r for r in drop_rows
                if r["domain_id"] == did and r["top20_hits"]
            ]
            if not hit and not dropped_hit:
                continue
            print(f"  --- domain {did} ({dname}) ---")
            print(
                f"      Top20 命中来自保留源 : {len(hit)} 个源"
                f"   来自建议剔除源 : {len(dropped_hit)} 个源"
            )
            for r in sorted(dropped_hit, key=lambda x: -x["top20_hits"]):
                print(
                    f"      [会被剔除] {str(r['name'])[:34]:<36} Top20 {r['top20_hits']:>3} 次"
                    f"  近30天 {r['articles_30d']:>4} 篇   ({r['reason']})"
                )

        print()
        print("=" * 88)
        print("  A 级: 零风险必删 (连续失败且零产出 / 从未抓过)")
        print("=" * 88)
        a_rows = [r for r in drop_rows if r["tier"] == "A"]
        print(f"  共 {len(a_rows)} 条。这些源近 30 天零产出、从未进过 Top20, 剔除不损失任何能力。")
        by_dom: dict[int, int] = {}
        for r in a_rows:
            by_dom[r["domain_id"]] = by_dom.get(r["domain_id"], 0) + 1
        for did, n in sorted(by_dom.items()):
            print(f"    domain {did}: {n} 条")

        print()
        print("=" * 88)
        print("  B 级: 跑题但有产出 (需你确认)")
        print("=" * 88)
        b_rows = sorted(
            [r for r in drop_rows if r["tier"] == "B"],
            key=lambda x: (-x["top20_hits"], -x["articles_30d"]),
        )
        print(f"  共 {len(b_rows)} 条。跑题类别是硬判定, 但它们有产出、部分还进过 Top20,")
        print("  剔除会改变 Top20 的内容构成 —— 所以这一档需要你拍板。")
        print()
        print(f"  {'域':<5}{'类别':<16}{'信源':<30}{'30天篇':>7}{'Top20':>7}  URL")
        for r in b_rows:
            print(
                f"  {r['domain_id']:<5}{str(r['offtopic_category']):<16}{str(r['name'])[:28]:<30}"
                f"{r['articles_30d']:>7}{r['top20_hits']:>7}  {str(r['url'])[:46]}"
            )

        out = Path(__file__).resolve().parent / "_source_drop_candidates.json"
        out.write_text(
            json.dumps(drop_rows, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
        )
        print(f"\n  清单已写入 {out.name}")

        # --- how much worker time is wasted on them ---
        q = text(
            """
            SELECT count(*), coalesce(sum(c), 0)
            FROM (
                SELECT s.id, count(a.id) AS c
                FROM sources s
                LEFT JOIN articles a ON a.source_id = s.id
                    AND a.fetched_at > now() - interval '30 days'
                GROUP BY s.id
            ) t
            """
        )
        r = (await db.execute(q)).one()
        total_arts = r[1]
        dropped_arts = sum(x["articles_30d"] for x in drop_rows)
        print()
        print("=" * 88)
        print("  剔除后能省下的抓取工作量 (近30天口径)")
        print("=" * 88)
        print(f"  近30天全部信源产出文章 : {total_arts} 篇")
        print(f"  建议剔除信源产出       : {dropped_arts} 篇 "
              f"({dropped_arts * 100 // max(total_arts, 1)}%)")
        print(f"  按单次抓取 ~30 秒估算, 每轮可省 {dropped_arts * 30 // 3600} 小时 worker 时间")


if __name__ == "__main__":
    asyncio.run(main())
