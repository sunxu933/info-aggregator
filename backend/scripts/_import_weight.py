"""One-off: measure the RSS cost of each heavy dependency at import time.

Windows has no `resource` module, so use ctypes/psutil for the working set.
"""
import subprocess
import sys
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

BACKEND = Path(__file__).resolve().parent.parent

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
    ok = psapi.GetProcessMemoryInfo(kernel32.GetCurrentProcess(), ctypes.byref(c), c.cb)
    if not ok:
        raise OSError(ctypes.get_last_error(), "GetProcessMemoryInfo failed")
    return c.WorkingSetSize / 1024 / 1024

base = rss()
mod = sys.argv[1]
try:
    importlib.import_module(mod)
except Exception as e:
    print(f"ERROR {type(e).__name__}: {e}")
    sys.exit(2)
after = rss()
print(f"{after - base:.1f}")
"""

BASE = subprocess.run(
    [str(BACKEND / "venv" / "Scripts" / "python.exe"), "-c", CHILD, "sys"],
    capture_output=True, text=True, encoding="utf-8", errors="replace",
)

TARGETS = [
    "numpy",
    "sklearn.feature_extraction.text",
    "networkx",
    "trafilatura",
    "playwright.async_api",
    "sqlalchemy",
    "fastapi",
    "celery",
    "app.tasks.celery_app",
    "app.main",
]

print("=" * 66)
print("  每个依赖 import 后的工作集增量 (MB)")
print("=" * 66)
print(f"  {'module':<42} {'delta MB':>10}")
for t in TARGETS:
    r = subprocess.run(
        [str(BACKEND / "venv" / "Scripts" / "python.exe"), "-c", CHILD, t],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = (r.stdout or "").strip().splitlines()
    val = out[-1] if out else f"ERR rc={r.returncode}"
    print(f"  {t:<42} {val:>10}")
