"""比对两份探针输出,打印机器可判定的差分报告。

  python ia_diff.py <fat.json> <slim.json>

比对一律按 **seed 序号** 对齐 —— 两次 seed 产生的 article_id 不同。
"""
import contextlib
import json
import sys

with contextlib.suppress(Exception):
    sys.stdout.reconfigure(encoding="utf-8")

def _load(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


fat = _load(sys.argv[1])
slim = _load(sys.argv[2])

print("=" * 78)
print("SHADOW DIFFERENTIAL — 胖版(瘦身+修复前) vs 瘦版(修复+瘦身后)")
print("=" * 78)

print("\n[版本指纹]")
for k in sorted(fat["version"]):
    a, b = fat["version"][k], slim["version"][k]
    flag = "  <== 不同" if a != b else ""
    print(f"  {k:32} fat={a!r}  slim={b!r}{flag}")

print("\n[错误]")
print(f"  fat : {fat.get('errors')}")
print(f"  slim: {slim.get('errors')}")

print("\n[阶段结果]")
for stage in ("stage1", "stage2"):
    print(f"  --- {stage} ---")
    for label, d in (("fat ", fat), ("slim", slim)):
        v = d.get(stage)
        if v is None:
            print(f"    {label}: (无)")
        else:
            keep = {k: v[k] for k in list(v)[:9]}
            print(f"    {label}: {keep}")

print("\n[评分覆盖 / Top20]")
fc, sc = fat["snapshot"]["counts"], slim["snapshot"]["counts"]
for k in sorted(fc):
    flag = "  <== 不同" if fc[k] != sc[k] else ""
    print(f"  {k:10} fat={fc[k]:>4}  slim={sc[k]:>4}{flag}")

ftop = fat["snapshot"]["top20_ids"]
stop = slim["snapshot"]["top20_ids"]

# ⚠️ 两次运行的 article_id **必然不同**(各自 seed 出来的自增 id)。
#    所以 Top20 只能按 **seed 序号** 比,直接比 id 会得到 0/20 的假差异。
ftop_o = [fat["seeded"]["article_ids"].index(a) + 1 for a in ftop]
stop_o = [slim["seeded"]["article_ids"].index(a) + 1 for a in stop]
inter_o = set(ftop_o) & set(stop_o)
union_o = set(ftop_o) | set(stop_o)
jac_o = len(inter_o) / len(union_o) if union_o else 1.0

print("\n  [主判据] 按 seed 序号比对(跨运行唯一可比的口径)")
print(f"    fat  Top20 序号: {ftop_o}")
print(f"    slim Top20 序号: {stop_o}")
print(f"    集合交集: {len(inter_o)}/{len(union_o)}  Jaccard={jac_o:.3f}")
print(f"    集合完全相同: {sorted(ftop_o) == sorted(stop_o)}")
print(f"    排序逐位相同: {ftop_o == stop_o}")
if set(ftop_o) != set(stop_o):
    print(f"    仅 fat 有 : {sorted(set(ftop_o) - set(stop_o))}")
    print(f"    仅 slim 有: {sorted(set(stop_o) - set(ftop_o))}")

print("\n  [仅供参考] 原始 article_id(两次 seed 不同,跨运行不可比)")
print(f"    fat  Top20 ids : {ftop}")
print(f"    slim Top20 ids : {stop}")

print("\n[逐文章分数对比]  (按 seed 顺序对齐,两次 seed 的 id 不同)")
cols = ["p1_relevance_score", "p1_timeliness_score", "p1_importance_score",
        "p1_raw_score", "p2_depth_score", "p2_uniqueness_score",
        "p2_raw_score", "final_rank_score", "final_rank_percentile",
        "processing_status", "is_top20", "daily_rank"]


def by_ordinal(d):
    """按 seed 序号取出每篇文章的分数行。

    ⚠️ JSON 对象的键一定是字符串 —— 直接用 int 去 get 会全部落空,
    两边都在跟空字典比较,于是**永远报"完全一致"**。必须转回 int。
    """
    ids = d["seeded"]["article_ids"]
    per = {int(k): v for k, v in d["snapshot"]["per_article"].items()}
    return [per.get(i, {}) for i in ids]


fa_rows, sa_rows = by_ordinal(fat), by_ordinal(slim)

# 防呆:若行取不到,比对就是空对空,结论毫无意义 —— 必须显式报错
_resolved = sum(1 for r in fa_rows if r) + sum(1 for r in sa_rows if r)
if _resolved != 2 * len(fa_rows):
    raise SystemExit(
        f"[FATAL] 逐文章行未全部取到(仅 {_resolved}/{2 * len(fa_rows)})。"
        "per_article 的键与 article_ids 对不上,比对结果不可信。"
    )
print(f"\n  (逐文章行取到 {len(fa_rows)}/{len(fa_rows)} 胖 + "
      f"{len(sa_rows)}/{len(sa_rows)} 瘦,比对有效)")

diffs = []
for idx, (a, b) in enumerate(zip(fa_rows, sa_rows, strict=True)):
    row = []
    for c in cols:
        av, bv = a.get(c), b.get(c)
        if isinstance(av, float) and isinstance(bv, float):
            same = abs(av - bv) < 1e-6
        else:
            same = av == bv
        if not same:
            row.append(f"{c}: fat={av} slim={bv}")
    if row:
        diffs.append((idx, row))
print(f"  有差异的文章: {len(diffs)} / {len(fa_rows)}")
for idx, row in diffs[:12]:
    print(f"    第 {idx+1} 篇:")
    for r in row:
        print(f"       {r}")
if not diffs:
    print("  -> 逐文章分数完全一致(阶段一确定性 + 阶段二本次未触发围栏解析失败)")

print("\n[差异归因] 反推 LLM 阶段二相关性分")
print("  p2_raw = 0.25*depth + 0.25*uniqueness + 0.25*relevance_s2"
      " + 0.20*timeliness + 0.05*heuristic")
print("  ⚠️ relevance_s2 是 LLM 产物且**从不落库**(models/article.py 无该列),"
      "只能反推 —— 详见下表")


def _or_fallback(v):
    """复刻 aggregator 里的 `x or fallback` 语义:0.0 也会被当成假值降级。"""
    return v if v else 0.5


def implied_relevance(row):
    p2 = row.get("p2_raw_score")
    if p2 is None:
        return None
    depth = _or_fallback(row.get("p2_depth_score"))
    uniq = _or_fallback(row.get("p2_uniqueness_score"))
    time = _or_fallback(row.get("p1_timeliness_score"))
    heur = _or_fallback(row.get("p1_importance_score"))
    rest = 0.25 * depth + 0.25 * uniq + 0.20 * time + 0.05 * heur
    return (p2 - rest) / 0.25


attr_rows = []
for i, (a, b) in enumerate(zip(fa_rows, sa_rows, strict=True)):
    ra, rb = implied_relevance(a), implied_relevance(b)
    attr_rows.append((i + 1, ra, rb))

print(f"    {'序号':>4} {'fat rel_s2':>12} {'slim rel_s2':>12} {'差':>10}")
rel_diffs = 0
for no, ra, rb in attr_rows:
    if ra is None or rb is None:
        continue
    d = rb - ra
    if abs(d) > 1e-6:
        rel_diffs += 1
    print(f"    {no:>4} {ra:>12.6f} {rb:>12.6f} {d:>+10.6f}")
print(f"  → 反推出的相关性分有差异的文章: {rel_diffs}/{len(attr_rows)}")
print("  (若此数与上面'有差异的文章'数一致,则 p2 差异**全部**来自"
      " LLM 的相关性分,即模型采样噪声)")

print("\n[Top20 排名对比]  (按 seed 顺序)")
for label, d in (("fat ", fat), ("slim", slim)):
    ids = d["seeded"]["article_ids"]
    pos = {aid: i + 1 for i, aid in enumerate(ids)}
    order = [pos.get(a, "?") for a in d["snapshot"]["top20_ids"]]
    print(f"  {label}: rank -> seed 序号 {order}")
print(f"  Top20 集合交集(seed 序号): {sorted(inter_o)}")
print(f"  Top20 排名完全一致: {ftop_o == stop_o}")

print("\n[四层去重探针 — 5 篇输入(3 篇同内容同标题 + 2 篇唯一)]")
print(f"  fat : {fat.get('dedup')}")
print(f"  slim: {slim.get('dedup')}")

print("\n[结论摘要]")
d = fat.get("dedup", {})
s = slim.get("dedup", {})
if d.get("kept") == 0 and (s.get("kept") or 0) > 0:
    print("  !! 关键差异: 胖版在 Redis 不可用时把整批文章全部丢弃(kept=0);")
    print(f"     瘦版正确保留(kept={s.get('kept')})。这不是'去重',是'静默删除'。")
if fc == sc:
    print(
        "  评分链路: 两版覆盖度相同 "
        f"(p1={fc.get('p1')} p2={fc.get('p2')} "
        f"final={fc.get('final')} top20={fc.get('top20')}),本次未复现围栏解析失败。"
    )
    print("     (生产日志里的 'Failed to parse DeepSeek response' 属真实故障,但需要另一种输入才会复现。)")
