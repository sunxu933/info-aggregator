# -*- coding: utf-8 -*-
"""Time individual queries through the live backend chain to find the slow leg."""

import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import requests

from app.services.source_discovery.strategies.search_supplement import (
    SearchSupplementStrategy,
)

s = SearchSupplementStrategy(session=MagicMock(), daily_limit=10, results_per_query=10)

# Leg 1: raw Bing latency
t0 = time.perf_counter()
r = requests.get(
    "https://cn.bing.com/search",
    params={"q": "智慧建筑 行业资讯", "count": "10"},
    headers=s._http_headers(),
    timeout=30,
)
t1 = time.perf_counter()
n_bing = len(set(re.findall(r'class="b_algo', r.text))) if (re := __import__("re")) else 0
print(f"bing raw: {t1 - t0:.2f}s status={r.status_code} bytes={len(r.text)} b_algo={r.text.count('b_algo')}")

# Leg 2: full chain, 3 queries
for q in ["智慧建筑 行业资讯", "AI 资讯", "智能家居 平台"]:
    t0 = time.perf_counter()
    results = s._search_web(query=q, num_results=10)
    t1 = time.perf_counter()
    backends = {r_.metadata.get("backend") for r_ in results}
    print(f"chain {q!r}: {t1 - t0:.2f}s n={len(results)} backends={backends} health={s.backend_health()}")

# Leg 3: sogou chain latency (force bing dead)
s._dead_backends.add("bing")
t0 = time.perf_counter()
results = s._search_web(query="智慧建筑 资讯", num_results=10)
t1 = time.perf_counter()
print(f"sogou chain: {t1 - t0:.2f}s n={len(results)} health={s.backend_health()}")
