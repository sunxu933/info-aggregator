"""Analyze Redis fetch queue composition."""
import json
import sys
from collections import Counter

INPUT_FILE = sys.argv[1] if len(sys.argv) > 1 else "/tmp/fetch_queue.txt"

tasks = []
with open(INPUT_FILE) as f:
    for line in f:
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
            h = d.get("headers", {})
            task = h.get("task", "")
            argsrepr = h.get("argsrepr", "")
            retries = h.get("retries", 0)
            tasks.append((task, argsrepr, retries))
        except Exception as e:
            print(f"Parse error: {e}", file=sys.stderr)

combo = Counter()
retries_by_args = {}
for t, a, r in tasks:
    combo[(t, a)] += 1
    retries_by_args[(t, a)] = max(retries_by_args.get((t, a), 0), r)

print(f"Total tasks in queue: {len(tasks)}")
print()
print("Top 20 (task, args) by count:")
for (t, a), n in combo.most_common(25):
    short_t = t.split(".")[-1] if t else ""
    print(f"  {n:4}  retries={retries_by_args[(t,a)]:3}  {short_t:30}  args={a}")

phase3_ids = {60, 102, 126, 178, 181, 187, 188, 196}
phase3_in_queue = []
for t, a, r in tasks:
    if t.endswith("fetch_source_task"):
        nums = a.strip("()").strip(",").split(",")
        for n in nums:
            n = n.strip()
            if n.isdigit() and int(n) in phase3_ids:
                phase3_in_queue.append((int(n), r))

print()
print(f"Phase 3 tasks in queue: {len(phase3_in_queue)}")
for sid, r in phase3_in_queue:
    print(f"  source_id={sid}  retries={r}")
