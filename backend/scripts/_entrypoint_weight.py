"""One-off: report which heavy third-party libs get pulled in by importing the
real entry points, and how much resident memory that costs.

Run after the lazy-import change to confirm sklearn / trafilatura / networkx
are no longer loaded at import time.
"""
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BACKEND = Path(__file__).resolve().parent.parent
PY = str(BACKEND / "venv" / "Scripts" / "python.exe")

CHILD = r"""
import sys, importlib, ctypes
from ctypes import wintypes

class PMC(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
psapi = ctypes.WinDLL("psapi", use_last_error=True)
psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
kernel32.GetCurrentProcess.argtypes = []
kernel32.GetCurrentProcess.restype = ctypes.c_void_p

def rss():
    c = PMC(); c.cb = ctypes.sizeof(PMC)
    psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    return c.WorkingSetSize / 1024 / 1024

base = rss()
importlib.import_module(sys.argv[1])
after = rss()
heavy = [m for m in ("sklearn", "scipy", "trafilatura", "networkx", "playwright", "numpy", "bs4")
         if m in sys.modules]
print(f"{after - base:.1f}|{','.join(heavy) if heavy else '(none)'}")
"""

TARGETS = ["app.tasks.celery_app", "app.main", "app.tasks.fetch_tasks", "app.tasks.discovery_tasks"]

print("=" * 74)
print("  入口 import 成本 与 被拉入的重依赖")
print("=" * 74)
print(f"  {'entry point':<32} {'delta MB':>9}  heavy libs loaded")
for t in TARGETS:
    r = subprocess.run(
        [PY, "-c", CHILD, t],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = (r.stdout or "").strip().splitlines()
    val = out[-1] if out else f"ERR rc={r.returncode}"
    if "|" in val:
        mb, libs = val.split("|", 1)
        print(f"  {t:<32} {mb:>9}  {libs}")
    else:
        print(f"  {t:<32} {val:>9}")
