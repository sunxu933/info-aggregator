"""原始材料采集器:活库污染检查 + git 考古。

  python ia_archaeology.py [repo_root]

产出的三块「原始材料」:
  1. 主库是否被探针污染(证明差分没碰生产数据)
  2. 每个生产模块最后一次被 git 提交触碰的时间(证明哪些代码长期没人动过)
  3. 全仓提交时间分布
"""
import asyncio
import contextlib
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

with contextlib.suppress(Exception):
    sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(sys.argv[1] if len(sys.argv) > 1 else
            Path(__file__).resolve().parents[2]).resolve()
BACKEND = ROOT / "backend"
MAIN_DSN = os.environ.get(
    "PROBE_MAIN_DSN",
    "postgresql://postgres:postgres@localhost:5433/info_aggregator",
)

print("=" * 78)
print("[原始材料 1] 活库未被探针污染?")
print("=" * 78)


async def check_main():
    import asyncpg
    c = await asyncpg.connect(MAIN_DSN, timeout=8)
    n = await c.fetchval("select count(*) from articles where title like 'PROBE-%'")
    d = await c.fetchval("select count(*) from domains where name like 'PROBE-%'")
    tot = await c.fetchval("select count(*) from articles")
    print(f"  主库 PROBE- 文章: {n}   PROBE- 领域: {d}   主库文章总数: {tot}")
    await c.close()


asyncio.run(check_main())

print()
print("=" * 78)
print("[原始材料 2] git 考古:生产模块最后一次被提交触碰的时间")
print("=" * 78)

mods = sorted(
    p for p in (BACKEND / "app").rglob("*.py")
    if "__pycache__" not in p.parts
)
rows = []
for p in mods:
    rel = p.relative_to(ROOT).as_posix()
    out = subprocess.run(
        ["git", "-C", str(ROOT), "log", "-1", "--format=%cs", "--", rel],
        capture_output=True, text=True,
    ).stdout.strip()
    rows.append((out or "never", rel))

rows.sort()
stale = [r for r in rows if r[0] and r[0] < "2026-07-01"]
print(f"  2026-07 之后从未被提交触碰过的生产模块: {len(stale)} / {len(rows)}")
for d, rel in stale[:30]:
    print(f"    {d}  {rel}")

print()
print("=" * 78)
print("[原始材料 3] 全仓最后一次提交时间分布")
print("=" * 78)
c = Counter(d[:7] for d, _ in rows if d)
for k in sorted(c):
    print(f"  {k}  {c[k]:>3} 个模块")
