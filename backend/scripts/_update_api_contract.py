"""更新 API 契约基线（新增政策查询端点）。"""
import json
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

p = pathlib.Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "api_contract.json"
data = json.loads(p.read_text(encoding="utf-8"))
added = [
    "GET /api/v1/policy/documents",
    "GET /api/v1/policy/facets",
]
for a in added:
    if a not in data:
        data.append(a)
data = sorted(set(data))
p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"基线端点数: {len(data)}（新增 {added}）")
