"""重复实验分析器:把「代码差异」和「LLM 噪声」分开。

  python ia_repeat.py <version> <run1.json> <run2.json> ... -- <version2> <run...>

判据(每一维分开判):
  * 同版本内噪声幅度 spread = max(各轮) - min(各轮)
  * 跨版本差距 gap = |mean(版本A) - mean(版本B)|
  * gap <= spread  -> 差异落在噪声带内,**无法证明是代码差异**
  * gap >  spread  -> 超出噪声带,**是真实的代码差异**

判定必须逐维做:
  - p1_*  是确定性的 -> 同版本内 spread 必须恒为 0,此时任何 gap>0 都是代码差异
  - p2_*  依赖 LLM   -> 同版本内 spread 天然非 0,只能比 gap 与 spread 的关系
  - dedup 是确定性的 -> 直接看 kept 数
"""
import contextlib
import json
import sys

with contextlib.suppress(Exception):
    sys.stdout.reconfigure(encoding="utf-8")

DIMS = [
    "p1_relevance_score", "p1_timeliness_score", "p1_importance_score",
    "p1_raw_score",
    "p2_depth_score", "p2_uniqueness_score", "p2_raw_score",
    "final_rank_score",
]


def load(paths):
    out = []
    for p in paths:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        per = {int(k): v for k, v in d["snapshot"]["per_article"].items()}
        rows = [per.get(i, {}) for i in d["seeded"]["article_ids"]]
        out.append(rows)
    return out


def collect(runs, col):
    """返回 [[第1轮的值, 第2轮的值, ...], ...] —— 每个文章一行。"""
    n = len(runs[0])
    cols = []
    for i in range(n):
        vals = []
        for r in runs:
            v = r[i].get(col)
            vals.append(v if isinstance(v, (int, float)) else None)
        cols.append(vals)
    return cols


def spread(vals):
    vs = [v for v in vals if v is not None]
    return (max(vs) - min(vs)) if len(vs) > 1 else 0.0


def mean(vals):
    vs = [v for v in vals if v is not None]
    return sum(vs) / len(vs) if vs else None


def parse_args(argv):
    groups = {}
    cur = None
    for a in argv:
        if a == "--":
            cur = None
            continue
        if a.endswith(".json"):
            groups.setdefault(cur, []).append(a)
        else:
            cur = a
    return groups


def main():
    groups = parse_args(sys.argv[1:])
    names = list(groups)
    if len(names) != 2:
        raise SystemExit("用法: ia_repeat.py <版本A> <a1.json> <a2.json> -- <版本B> <b1.json> <b2.json>")
    a_name, b_name = names
    a_runs = load(groups[a_name])
    b_runs = load(groups[b_name])

    print("=" * 78)
    print(f"重复实验分析 —— {a_name}({len(a_runs)} 轮) vs {b_name}({len(b_runs)} 轮)")
    print("=" * 78)
    for n, runs in ((a_name, a_runs), (b_name, b_runs)):
        print(f"  {n}: {len(runs)} 轮, 每轮 {len(runs[0])} 篇")

    print("\n[第一层] 确定性维度:同版本内必须完全不动")
    for col in ["p1_relevance_score", "p1_timeliness_score",
                "p1_importance_score", "p1_raw_score"]:
        a_sp = max(spread(v) for v in collect(a_runs, col))
        b_sp = max(spread(v) for v in collect(b_runs, col))
        a_cols = collect(a_runs, col)
        b_cols = collect(b_runs, col)
        gaps = []
        for i in range(len(a_cols)):
            ma, mb = mean(a_cols[i]), mean(b_cols[i])
            if ma is not None and mb is not None:
                gaps.append(abs(ma - mb))
        max_gap = max(gaps) if gaps else 0.0
        verdict = "✅ 行为等价" if (a_sp == 0 and b_sp == 0 and max_gap == 0) else "❌ 有差异"
        print(f"  {col:<26} 同版本内spread A={a_sp:g} B={b_sp:g} | "
              f"跨版本max|Δmean|={max_gap:g}  {verdict}")

    print("\n[第二层] LLM 维度:gap 与同版本内 spread 比较")
    print("  (spread = 同版本多轮之间的极差; gap = 跨版本均值差)")
    for col in ["p2_depth_score", "p2_uniqueness_score", "p2_raw_score",
                "final_rank_score"]:
        a_cols = collect(a_runs, col)
        b_cols = collect(b_runs, col)
        rows = []
        over = 0
        for i in range(len(a_cols)):
            sa, sb = spread(a_cols[i]), spread(b_cols[i])
            ma, mb = mean(a_cols[i]), mean(b_cols[i])
            if ma is None or mb is None:
                continue
            gap = abs(ma - mb)
            band = max(sa, sb)
            rows.append((i + 1, ma, mb, gap, sa, sb, band))
            if gap > band + 1e-9:
                over += 1
        print(f"\n  --- {col} ---")
        print(f"    {'篇':>3} {a_name+'均值':>12} {b_name+'均值':>12} "
              f"{'gap':>9} {'spreadA':>9} {'spreadB':>9} {'判定':>10}")
        for no, ma, mb, gap, sa, sb, band in rows:
            v = "超出噪声带" if gap > band + 1e-9 else "噪声带内"
            print(f"    {no:>3} {ma:>12.6f} {mb:>12.6f} {gap:>9.6f} "
                  f"{sa:>9.6f} {sb:>9.6f} {v:>10}")
        print(f"    -> 超出噪声带的文章: {over}/{len(rows)}")

    print("\n[第三层] 确定性能力位:四层去重")
    for n, path in zip((a_name, b_name), groups.values(), strict=True):
        kept = []
        for p in path:
            with open(p, encoding="utf-8") as f:
                kept.append(json.load(f).get("dedup", {}).get("kept"))
        print(f"  {n}: kept = {kept}  "
              f"({'全部一致' if len(set(kept)) == 1 else '存在差异'})")


if __name__ == "__main__":
    main()
