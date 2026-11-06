"""Detached launcher for the Next.js frontend (node.exe runs next directly,
bypassing the next.cmd console window).

Production mode is the default: `next dev` recompiles a route on first
request, which cost 50-80 seconds per cold page on this box and made the
console feel flaky (the same symptom as an outage). `next start` serves the
prebuilt output instead: sub-second responses, no compiler in the runtime.

    npm --prefix frontend run build     # produce .next/ once
    python scripts\\launch_frontend.py  # serve it

Set FRONTEND_MODE=development to fall back to `next dev` (useful while
editing the UI). If no production build exists, the launcher falls back to
dev automatically and says so in the log.
"""
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000

SCRIPT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPT_DIR))
from _celery_guard import launch_lock  # noqa: E402  (需要先有 SCRIPT_DIR)

PROJECT_DIR = SCRIPT_DIR.parent
FRONTEND_DIR = PROJECT_DIR / "frontend"
LOG_FILE = str(PROJECT_DIR / "logs" / "frontend.log")
PID_FILE = PROJECT_DIR / "logs" / "frontend.pid"
BUILD_MARKER = FRONTEND_DIR / ".next" / "BUILD_ID"

os.makedirs(os.path.dirname(LOG_FILE), exist_ok=True)

node_exe = shutil.which("node") or r"C:\Program Files\nodejs\node.exe"
next_js = str(FRONTEND_DIR / "node_modules" / "next" / "dist" / "bin" / "next")
env = os.environ.copy()
env["PYTHONUTF8"] = "1"

# The production build lives in its own directory so it never collides
# with a running dev server (sharing `.next` made `next start` fail every
# dynamic route with a 500 -- measured 2026-10-29).
dist_dir = os.environ.get("NEXT_DIST_DIR", "").strip()
if not dist_dir:
    dist_dir = ".next-prod" if (FRONTEND_DIR / ".next-prod" / "BUILD_ID").exists() else ".next"
env["NEXT_DIST_DIR"] = dist_dir
BUILD_MARKER = FRONTEND_DIR / dist_dir / "BUILD_ID"

# 产物新陈检查 (诊断 C1): launcher 只看 BUILD_ID 存在就优先服务 .next-prod,
# 哪怕它是几个月前的旧构建 —— 源码已改而产物未重建时, 静默服务陈旧前端。
# 这里只告警不拦截 (重建是显式动作, 拦截会让 watchdog 在构建期间反复拉起)。
if dist_dir == ".next-prod" and BUILD_MARKER.exists():
    build_mtime = BUILD_MARKER.stat().st_mtime
    newest_src = build_mtime
    for sub in ("app", "components", "lib"):
        d = FRONTEND_DIR / sub
        if d.exists():
            newest_src = max(newest_src, max((f.stat().st_mtime for f in d.rglob("*") if f.is_file()), default=newest_src))
    if newest_src > build_mtime + 60:  # 60s 容忍构建期间源码不再变动
        age_min = (newest_src - build_mtime) / 60
        print(
            f"WARNING: .next-prod build is older than newest frontend source "
            f"by ~{age_min:.0f} min -- run `NEXT_DIST_DIR=.next-prod npm run build` "
            f"or the served UI silently lags the code."
        )

mode = os.environ.get("FRONTEND_MODE", "production").strip().lower()
if mode == "production" and not BUILD_MARKER.exists():
    print(
        "WARNING: no production build found "
        f"({BUILD_MARKER} missing) -- falling back to `next dev`."
    )
    mode = "development"

next_args = ["start" if mode == "production" else "dev", "-p", "3000"]


def _port_up(port: int, timeout: float = 1.0) -> bool:
    """True when something already accepts connections on 127.0.0.1:port."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


# 端口检查 + spawn + 写 PID 是 check-then-spawn: 与 launch_backend.py 相同
# 的竞态 (并发 spawn 一个即死进程, frontend.pid 被死 PID 覆盖, observed
# 2026-11-05)。参照 launch_worker.py 用 launch_lock 把整段变为跨进程原子。
with launch_lock() as locked:
    if not locked:
        # 只在锁被卡住的 launcher 占满整个等待窗时到达; 正常并发会被等待吸收。
        print("SKIP: launch lock stayed busy; another launcher stuck?")
        raise SystemExit(0)

    if _port_up(3000):
        # Same reason as launch_backend.py: spawning against an occupied port
        # creates an instantly-dead process and overwrites frontend.pid with a
        # dead PID (observed 2026-11-05).
        print("SKIP: frontend already listening on :3000")
        raise SystemExit(0)

    with open(LOG_FILE, "ab") as logf:
        logf.write(
            f"\n--- launching frontend in {mode} mode "
            f"(distDir={dist_dir}): next {' '.join(next_args)}\n".encode()
        )
        logf.flush()
        proc = subprocess.Popen(
            [node_exe, next_js, *next_args],
            cwd=str(FRONTEND_DIR), env=env,
            stdout=logf, stderr=logf, stdin=subprocess.DEVNULL,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
            close_fds=True,
        )
    Path(PID_FILE).write_text(str(proc.pid))
    print(f"FRONTEND_PID={proc.pid} MODE={mode}")
