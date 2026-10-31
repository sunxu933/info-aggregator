"""One-off: what does each celery role actually pay for, and what is the
throughput ceiling?

Two questions the previous round left open:

1. ``celery_app.include`` loads all five task modules into every worker.
   How much does that cost each role, and would a per-worker task set help?
2. The fetch worker runs ``--pool=solo`` (one task at a time). Is the
   arrival rate above or below the service rate?
"""
import asyncio
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BACKEND = Path(__file__).resolve().parent.parent
PY = str(BACKEND / "venv" / "Scripts" / "python.exe")

CHILD = r"""
import sys, importlib, ctypes, time
from ctypes import wintypes

class PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
k32.GetCurrentProcess.argtypes = []
k32.GetCurrentProcess.restype = ctypes.c_void_p

def rss():
    c = PMC(); c.cb = ctypes.sizeof(PMC)
    psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.WorkingSetSize / 1024 / 1024

t0 = time.monotonic()
base = rss()
for m in sys.argv[1].split(","):
    if m:
        importlib.import_module(m)
after = rss()
print(f"{after - base:.1f}|{time.monotonic() - t0:.1f}")
"""

ALL = ",".join([
    "app.tasks.fetch_tasks",
    "app.tasks.discovery_tasks",
    "app.tasks.scoring_tasks",
    "app.tasks.embedding_tasks",
    "app.tasks.monitor_tasks",
])

SCENARIOS = [
    ("beat 实际只需要调度表", "app.tasks.celery_app"),
    ("fetch worker 的全部任务模块", ALL),
    ("  只算 discovery_tasks", "app.tasks.discovery_tasks"),
    ("  只算 fetch_tasks", "app.tasks.fetch_tasks"),
    ("  只算 scoring_tasks", "app.tasks.scoring_tasks"),
    ("  只算 monitor_tasks", "app.tasks.monitor_tasks"),
    ("  只算 embedding_tasks", "app.tasks.embedding_tasks"),
    ("API 进程 (app.main)", "app.main"),
]

print("=" * 74)
print("  各角色 import 成本 (干净进程里的工作集增量)")
print("=" * 74)
print(f"  {'场景':<38}{'delta MB':>10}{'耗时s':>9}")
for label, mods in SCENARIOS:
    r = subprocess.run(
        [PY, "-c", CHILD, mods],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = (r.stdout or "").strip().splitlines()
    val = out[-1] if out else f"ERR rc={r.returncode}"
    if "|" in val:
        mb, sec = val.split("|")
        print(f"  {label:<38}{mb:>10}{sec:>9}")
    else:
        print(f"  {label:<38}{val:>10}")
