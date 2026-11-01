"""One-off: mine the vocabulary for domain 9's semantic_config.

Two sides, both mined from real articles rather than invented:

  tech_groups     -- terms that actually appear in the articles of the
                     domain's on-topic sources (Top20 hitters + top-quartile
                     relevance).
  off_topic_groups-- terms that distinguish the articles of the known
                     off-topic sources (lottery / sports / lifestyle /
                     legal / local government / forums) from the rest.

Both are candidates for the config; the grouping is done by a human
after seeing this output.
"""
import asyncio
import re
import sys
from collections import Counter
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.db.base import get_db_context  # noqa: E402

DOMAIN = 9

# Very common Chinese/English fragments that carry no topical signal.
STOP = set(
    """
的 了 和 是 在 我 有 就 不 人 都 一 一个 上 也 很 到 说 要 去 你 会 着 没有 看 好 自己 这
年 月 日 时 分 秒 这 那 其 该 之 与 及 等 中 大 小 多 少 新 老 更 最 被 把 给 让 从 对 于
公司 企业 我们 他们 可以 能够 通过 进行 以及 但是 因为 所以 如果 已经 没有 一直 目前 记者
报道 表示 介绍 相关 内容 文章 网站 页面 官方 发布 宣布 举办 活动 合作 项目 产品 服务
the a an and or of to in for on with is are was were be been this that it its as at by
from has have not but we you they he she i or his her their our your can will would
news report says said new latest more most other some such via amp com www http https
""".split()
)

CJK = re.compile(r"[一-鿿]+")
WORD = re.compile(r"[A-Za-z][A-Za-z0-9+.\-]{1,24}")


def terms(texts: list[str], n_cjk=(2, 3, 4, 5), n_word=(1, 2, 3)) -> Counter:
    c: Counter = Counter()
    for t in texts:
        t = (t or "").lower()
        for run in CJK.findall(t):
            for n in n_cjk:
                for i in range(len(run) - n + 1):
                    g = run[i : i + n]
                    if g not in STOP and not any(ch in STOP for ch in g):
                        c[g] += 1
        for w in WORD.findall(t):
            lw = w.lower()
            if lw in STOP:
                continue
            c[lw] += 1
            parts = lw.split(".")
            for n in n_word:
                for i in range(len(parts) - n + 1):
                    g = ".".join(parts[i : i + n])
                    if g not in STOP:
                        c[g] += 1
    return c


async def main() -> None:
    async with get_db_context() as db:
        # ---- on-topic side: Top20 hitters + top-quartile relevance ----
        q = text(
            """
            SELECT s.id, s.name, s.url, count(a.id) AS arts,
                   count(a.id) FILTER (WHERE a.is_top20) AS hits,
                   round(avg(a.p1_relevance_score)::numeric, 3) AS avg_rel
            FROM sources s
            JOIN articles a ON a.source_id = s.id
                AND a.fetched_at > now() - interval '60 days'
            WHERE s.domain_id = :d AND s.is_active
            GROUP BY s.id, s.name, s.url
            HAVING count(a.id) FILTER (WHERE a.is_top20) > 0
                OR avg(a.p1_relevance_score) > 0.45
            ORDER BY hits DESC, avg_rel DESC
            LIMIT 25
            """
        )
        on_topic = (await db.execute(q, {"d": DOMAIN})).all()
        print("=" * 82)
        print(f"  1. domain {DOMAIN} 的对题信源 (Top20 命中 或 均相关>0.45)")
        print("=" * 82)
        print(f"  {'信源':<44}{'篇':>6}{'Top20':>7}{'均相关':>8}")
        for r in on_topic:
            print(f"  {str(r[1])[:42]:<44}{r[3]:>6}{r[4]:>7}{str(r[5]):>8}")

        on_ids = ",".join(str(r[0]) for r in on_topic)
        q = text(
            f"""
            SELECT a.title, a.excerpt FROM articles a
            WHERE a.source_id IN ({on_ids})
              AND a.fetched_at > now() - interval '60 days'
              AND a.title IS NOT NULL
            LIMIT 4000
            """
        )
        on_texts = [f"{r[0] or ''} {r[1] or ''}" for r in (await db.execute(q)).all()]
        print(f"\n  取到 {len(on_texts)} 篇对题文章用于挖掘")

        # ---- off-topic side: the sources we just deactivated ----
        q = text(
            """
            SELECT s.id, s.name, s.url, count(a.id) AS arts,
                   round(avg(a.p1_relevance_score)::numeric, 3) AS avg_rel
            FROM sources s
            JOIN articles a ON a.source_id = s.id
                AND a.fetched_at > now() - interval '60 days'
            WHERE s.domain_id = :d AND NOT s.is_active
            GROUP BY s.id, s.name, s.url
            ORDER BY arts DESC LIMIT 25
            """
        )
        off_topic = (await db.execute(q, {"d": DOMAIN})).all()
        print()
        print("=" * 82)
        print(f"  2. domain {DOMAIN} 的跑题信源 (已停用, 近60天产文最多)")
        print("=" * 82)
        print(f"  {'信源':<44}{'篇':>6}{'均相关':>8}")
        for r in off_topic:
            print(f"  {str(r[1])[:42]:<44}{r[3]:>6}{str(r[4]):>8}")

        off_ids = ",".join(str(r[0]) for r in off_topic)
        q = text(
            f"""
            SELECT a.title, a.excerpt FROM articles a
            WHERE a.source_id IN ({off_ids})
              AND a.fetched_at > now() - interval '60 days'
              AND a.title IS NOT NULL
            LIMIT 4000
            """
        )
        off_texts = [f"{r[0] or ''} {r[1] or ''}" for r in (await db.execute(q)).all()]
        print(f"\n  取到 {len(off_texts)} 篇跑题文章用于挖掘")

        on_c = terms(on_texts)
        off_c = terms(off_texts)

        # discriminative terms: frequent in one side, rare in the other
        print()
        print("=" * 82)
        print("  3. 判别性术语 (对题侧频次高, 跑题侧频次低)")
        print("=" * 82)
        scored = []
        for term, n_on in on_c.items():
            if n_on < 40:
                continue
            n_off = off_c.get(term, 0)
            ratio = n_on / (n_off + 5)
            if ratio >= 3.0:
                scored.append((ratio, n_on, n_off, term))
        scored.sort(reverse=True)
        print(f"  {'术语':<28}{'对题次':>8}{'跑题次':>8}{'倍数':>8}")
        for ratio, n_on, n_off, term in scored[:70]:
            print(f"  {term:<28}{n_on:>8}{n_off:>8}{ratio:>8.1f}")

        print()
        print("=" * 82)
        print("  4. 跑题侧判别性术语 (跑题次 >> 对题次)")
        print("=" * 82)
        scored2 = []
        for term, n_off in off_c.items():
            if n_off < 40:
                continue
            n_on = on_c.get(term, 0)
            ratio = n_off / (n_on + 5)
            if ratio >= 3.0:
                scored2.append((ratio, n_off, n_on, term))
        scored2.sort(reverse=True)
        print(f"  {'术语':<28}{'跑题次':>8}{'对题次':>8}{'倍数':>8}")
        for ratio, n_off, n_on, term in scored2[:50]:
            print(f"  {term:<28}{n_off:>8}{n_on:>8}{ratio:>8.1f}")


asyncio.run(main())
