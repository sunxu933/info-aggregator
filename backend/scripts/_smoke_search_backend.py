# -*- coding: utf-8 -*-
"""Live smoke: run the real backend chain through SearchSupplementStrategy._search_web.

No DB session needed for the search path — pass a MagicMock session. Evidence only.
"""

import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.stdout.reconfigure(encoding="utf-8")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.services.source_discovery.strategies.search_supplement import (
    SearchSupplementStrategy,
)

s = SearchSupplementStrategy(session=MagicMock(), daily_limit=10, results_per_query=10)

for query in ["智慧建筑 行业资讯", "PropTech news"]:
    results = s._search_web(query=query, num_results=10)
    print(f"\n=== {query!r} → {len(results)} results ===")
    for r in results[:5]:
        print(f"  [{r.metadata.get('backend')}] #{r.rank} {r.title}  ->  {r.url}")
    print(f"backend_health={s.backend_health()}")
    print(f"blacklist_hits={s.blacklist_hits()}")

# Also exercise a fallback path directly: force bing dead, sogou must serve
s2 = SearchSupplementStrategy(session=MagicMock(), daily_limit=10, results_per_query=10)
s2._dead_backends.add("bing")
results = s2._search_web(query="智慧工地 平台", num_results=10)
print(f"\n=== fallback (bing dead) 智慧工地 平台 → {len(results)} results ===")
for r in results[:5]:
    print(f"  [{r.metadata.get('backend')}] #{r.rank} {r.title}  ->  {r.url}")
print(f"backend_health={s2.backend_health()}")
