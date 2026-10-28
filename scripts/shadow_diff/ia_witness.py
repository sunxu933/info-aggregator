"""采集能力见证值 + API 端点清单。

  python ia_witness.py [repo_root]

「见证值」= 不看代码、只查活库就能判定某项能力是否真的在产出的数字。
见 docs/CAPABILITY-MATRIX.md 中每个能力行的「见证方式」。
"""
import asyncio
import contextlib
import os
import sys
from collections import Counter
from pathlib import Path

with contextlib.suppress(Exception):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else
            Path(__file__).resolve().parents[2]).resolve()
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)

from app.main import app  # noqa: E402

prefix = Counter()
total = 0
for r in app.routes:
    p = getattr(r, "path", "")
    if not p.startswith("/api/v1"):
        continue
    total += 1
    parts = p.split("/")
    prefix["/".join(parts[:4])] += 1
print("=" * 72)
print("API 端点清单(当前,live)")
print("=" * 72)
for k in sorted(prefix):
    print(f"  {prefix[k]:>3}  {k}")
print(f"  {total:>3}  TOTAL /api/v1/*")

print()
print("=" * 72)
print("活库见证值")
print("=" * 72)

MAIN_DSN = os.environ.get(
    "PROBE_MAIN_DSN",
    "postgresql://postgres:postgres@localhost:5433/info_aggregator",
)


async def main():
    import asyncpg
    c = await asyncpg.connect(MAIN_DSN, timeout=8)
    q = await c.fetchrow("""
        select (select count(*) from articles) as articles,
               (select count(*) from articles where p1_raw_score is not null) as p1,
               (select count(*) from articles where p2_raw_score is not null) as p2,
               (select count(*) from articles where final_rank_score is not null) as final,
               (select count(*) from articles where is_top20) as top20,
               (select count(*) from articles where is_duplicate) as dup,
               (select count(*) from articles where hidden_by_feedback) as hidden,
               (select count(*) from sources) as sources,
               (select count(*) from sources where last_fetch_at is not null) as src_fetched,
               (select count(*) from sources where update_frequency is not null) as src_freq,
               (select count(*) from sources where authority_score is not null) as src_auth,
               (select count(*) from source_discoveries) as discoveries,
               (select count(*) from source_links) as links,
               (select count(*) from scoring_feedback) as feedback
    """)
    for k, v in dict(q).items():
        print(f"  {k:16} {v}")
    r = await c.fetch("""
        select discovery_method as m, count(*) as n from source_discoveries
        group by 1 order by 2 desc""")
    print("  发现产出:", [(x["m"], x["n"]) for x in r])
    r = await c.fetch("""
        select fetch_strategy as f, count(*) as n from sources group by 1 order by 2 desc""")
    print("  信源抓取策略:", [(x["f"], x["n"]) for x in r])
    await c.close()


asyncio.run(main())
