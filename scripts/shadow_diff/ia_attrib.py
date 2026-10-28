"""Top20 排名差异归因 + 阶段一单独比对。

  python ia_attrib.py <fat.json> <slim.json>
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

fids = fat["seeded"]["article_ids"]
sids = slim["seeded"]["article_ids"]
fper = {int(k): v for k, v in fat["snapshot"]["per_article"].items()}
sper = {int(k): v for k, v in slim["snapshot"]["per_article"].items()}

print("=" * 78)
print("Top20 排名差异归因(按 seed 序号)")
print("=" * 78)
fr = [fids.index(a) + 1 for a in fat["snapshot"]["top20_ids"]]
sr = [sids.index(a) + 1 for a in slim["snapshot"]["top20_ids"]]
print(f"  fat  rank 顺序: {fr}")
print(f"  slim rank 顺序: {sr}")
print(f"  集合一致: {sorted(fr) == sorted(sr)}   逐位一致: {fr == sr}")
print()
print("  被交换位置的分数对比:")
for pos in range(len(fr)):
    if fr[pos] != sr[pos]:
        a = fper[fids[fr[pos] - 1]]
        b = sper[sids[sr[pos] - 1]]
        print(f"    rank {pos+1}: fat 第{fr[pos]}篇 final={a.get('final_rank_score')} "
              f"| slim 第{sr[pos]}篇 final={b.get('final_rank_score')}")
        print(f"             fat p2_raw={a.get('p2_raw_score')} slim p2_raw={b.get('p2_raw_score')}")

print()
print("  最终排名分(两版逐篇对照,按 seed 序号):")
print(f"    {'序号':>4} {'fat final':>12} {'slim final':>12} {'fat p2':>10} {'slim p2':>10}")
for i in range(len(fids)):
    a = fper[fids[i]]
    b = sper[sids[i]]
    print(f"    {i+1:>4} {a.get('final_rank_score'):>12.6f} {b.get('final_rank_score'):>12.6f} "
          f"{a.get('p2_raw_score'):>10.4f} {b.get('p2_raw_score'):>10.4f}")

print()
print("=" * 78)
print("阶段一(确定性)单独比对:p1_* 是否逐篇一致")
print("=" * 78)
p1cols = ["p1_relevance_score", "p1_timeliness_score", "p1_importance_score", "p1_raw_score"]
bad = 0
for i in range(len(fids)):
    a, b = fper[fids[i]], sper[sids[i]]
    for c in p1cols:
        av, bv = a.get(c), b.get(c)
        if isinstance(av, float) and isinstance(bv, float):
            if abs(av - bv) > 1e-9:
                bad += 1
                print(f"    第{i+1}篇 {c}: {av} vs {bv}")
        elif av != bv:
            bad += 1
            print(f"    第{i+1}篇 {c}: {av} vs {bv}")
print(f"  阶段一不一致项: {bad}  ->  {'完全一致' if bad == 0 else '存在差异'}")
