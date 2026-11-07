"""
info-aggregator 全栈停止.

杀:
  - logs/*.pid 里登记的进程 (backend / celery worker / celery beat / frontend)
  - 兜底: 监听 8000 与 3000 的进程树
  - 命令行含 celery 且属于本项目的 pythonw.exe / python.exe
  - 命令行含 watchdog.py 且属于本项目的 python 进程 (避免停止中途被拉起)

停:
  - 写 logs/watchdog-pause 暂停看门狗自愈。否则计划任务 (每 5 分钟) 会在
    下一个周期把 backend/celery/frontend 全部拉回, "停止"停不干净。
    start_all.py 启动时自动清除该标记恢复自愈。

不杀 Redis (Memurai 服务) 与 PostgreSQL (Windows 原生服务) —— 两者都是常驻依赖,
下次启动会复用。

关于 wmic: 旧版本这里用 `wmic process ...` 找 celery 进程, 但 wmic 已在
Windows 11 / 新版 Windows 10 上被移除, 结果是"停止"后 celery 进程往往还活着。
现改用 PowerShell 的 Get-CimInstance (仓库内 _celery_guard.py 早已这么用)。

用法:
    python scripts\\stop_all.py
"""
from __future__ import annotations

import contextlib
import re
import subprocess
import sys
import time
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = PROJECT_DIR / "logs"
PAUSE_FLAG = LOG_DIR / "watchdog-pause"

# Make stdout/stderr safe on a Chinese Windows console (code page 936).
sys.path.insert(0, str(PROJECT_DIR / "backend"))
try:
    from app.utils.console import setup_safe_console

    setup_safe_console()
except Exception:  # noqa: BLE001 - never block shutdown on a console tweak
    pass

# 复用 _celery_guard 的进程查询工具 (绝对路径 PowerShell + 命令行读取)。
sys.path.insert(0, str(PROJECT_DIR / "scripts"))
from _celery_guard import _POWERSHELL_EXE, _pid_cmdline  # noqa: E402

PID_FILES = [
    "backend.pid",
    "celery-worker.pid",
    "celery-fetch.pid",
    "celery-discovery.pid",
    "celery-beat.pid",
    "frontend.pid",
]


def get_listener_pid(port: int) -> str | None:
    """Return the PID listening on ``port`` (Windows only)."""
    result = subprocess.run(
        "netstat -ano", capture_output=True, text=True, shell=True
    )
    # stdout 在被安全策略拦截等异常路径下可能为 None
    for line in (result.stdout or "").splitlines():
        if "LISTENING" in line and f":{port} " in line:
            m = re.search(r"(\d+)\s*$", line.strip())
            if m:
                return m.group(1)
    return None


def kill_tree(pid: str) -> None:
    r = subprocess.run(
        f"taskkill /F /T /PID {pid}", shell=True, capture_output=True, text=True
    )
    # text=True 下 stdout/stderr 理论上是 str, 但某些超时/异常路径可能为 None
    out = (r.stdout or "").strip() or (r.stderr or "").strip() or "ok"
    print(f"    taskkill -> {out}")


# 杀前身份校验的标记: 命令行含任一标记才认定是本项目进程。
_OWN_MARKERS = ("info-aggregator", "celery", "uvicorn", "next")


def _belongs_to_project(pid: str) -> tuple[bool, str]:
    """(是否属于本项目, 判定说明), 供按 PID 硬杀前的身份校验。

    PID 文件可能过期 (PID 已被无关进程复用), 端口兜底更是"谁占端口杀谁"
    -- 而 taskkill /F /T 是连树硬杀, 杀错进程的代价远大于漏杀一个本就
    将死的进程。判定标准: 命令行含 info-aggregator / celery / uvicorn /
    next 任一标记。拿不到命令行 (进程刚退出、权限不足等) 一律保守不杀。
    """
    try:
        cmdline = _pid_cmdline(int(pid))
    except (OSError, ValueError):
        return False, "无法读取进程命令行"
    if cmdline is None:
        return False, "拿不到命令行 (进程可能刚退出), 保守不杀"
    low = cmdline.lower()
    for marker in _OWN_MARKERS:
        if marker in low:
            return True, marker
    return False, f"命令行不像本项目进程: {cmdline[:120]!r}"


def kill_from_pid_files() -> int:
    """Kill processes recorded in logs/*.pid (杀前校验进程身份)."""
    killed = 0
    for name in PID_FILES:
        pf = LOG_DIR / name
        if not pf.exists():
            continue
        try:
            pid = pf.read_text(encoding="utf-8").strip()
        except OSError:
            pid = ""
        if pid.isdigit():
            print(f"  {name} PID={pid}")
            owned, reason = _belongs_to_project(pid)
            if owned:
                kill_tree(pid)
                killed += 1
            else:
                # 身份不符宁漏杀不误杀: PID 可能已被无关程序复用。
                print(f"    跳过硬杀 (身份不符: {reason})")
        # PID 文件本身无论如何都清掉, 下次启动会重写。
        with contextlib.suppress(OSError):
            pf.unlink()
    return killed


def find_celery_processes() -> list[str]:
    """Return PIDs of celery processes belonging to this project.

    Uses PowerShell's Get-CimInstance. ``wmic`` has been removed from recent
    Windows builds, which silently left celery running after "stop".
    """
    ps = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -match 'python(w)?\\.exe' -and "
        "$_.CommandLine -match 'celery' -and "
        "$_.CommandLine -match 'info-aggregator' } | "
        "Select-Object -ExpandProperty ProcessId"
    )
    result = subprocess.run(
        [_POWERSHELL_EXE, "-NoProfile", "-Command", ps],
        capture_output=True,
        text=True,
        timeout=60,
    )
    pids: list[str] = []
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(line)
    return pids


def kill_celery() -> None:
    pids = find_celery_processes()
    if not pids:
        print("  (未找到 celery 进程, 可能已停)")
        return
    for pid in pids:
        print(f"  celery PID={pid}")
        kill_tree(pid)


def pause_watchdog() -> None:
    """Pause the scheduled watchdog so a tick cannot resurrect the stack.

    A tick firing mid-stop would relaunch services while we are still killing
    them; a tick after the stop brings the whole stack back within 5 minutes
    (the old behaviour only printed a warning). Every future pass is a no-op
    until start_all.py clears the flag.
    """
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    PAUSE_FLAG.write_text(
        "paused by stop_all.py at " + time.strftime("%Y-%m-%d %H:%M:%S") + "\n",
        encoding="ascii",
    )
    print("  已写入 logs/watchdog-pause (start_all 启动时自动清除)")


def find_watchdog_processes() -> list[str]:
    """Return PIDs of running watchdog instances of this project.

    The filter deliberately mirrors find_celery_processes: the PowerShell
    process running our own query is excluded by the python(w)?.exe name
    filter, and stop_all.py's own command line contains neither pattern.
    """
    ps = (
        "Get-CimInstance Win32_Process | "
        "Where-Object { $_.Name -match 'python(w)?\\.exe' -and "
        "$_.CommandLine -match 'watchdog\\.py' -and "
        "$_.CommandLine -match 'info-aggregator' } | "
        "Select-Object -ExpandProperty ProcessId"
    )
    result = subprocess.run(
        [_POWERSHELL_EXE, "-NoProfile", "-Command", ps],
        capture_output=True,
        text=True,
        timeout=60,
    )
    pids: list[str] = []
    for line in result.stdout.splitlines():
        line = line.strip()
        if line.isdigit():
            pids.append(line)
    return pids


def kill_running_watchdogs() -> None:
    """Kill watchdog instances mid-pass; the tree kill also covers any
    launcher child they are waiting on (a half-spawned stack)."""
    pids = find_watchdog_processes()
    if not pids:
        print("  (无运行中的看门狗实例)")
        return
    for pid in pids:
        print(f"  watchdog PID={pid}")
        kill_tree(pid)


def main() -> None:
    print("停止 info-aggregator 服务...")

    print("  暂停看门狗:")
    pause_watchdog()
    kill_running_watchdogs()

    print("  PID 文件登记的进程:")
    kill_from_pid_files()

    print("  端口兜底:")
    for port, name in [(8000, "backend"), (3000, "frontend")]:
        pid = get_listener_pid(port)
        if pid:
            print(f"    {name} (port {port}) PID={pid}")
            # 端口可能被无关程序占用: 同样校验身份后才动手。
            owned, reason = _belongs_to_project(pid)
            if owned:
                kill_tree(pid)
            else:
                print(f"      跳过硬杀 (身份不符: {reason})")
        else:
            print(f"    {name} (port {port}) 未运行")

    print("  celery worker/beat:")
    kill_celery()

    print("完成. Redis(Memurai 服务) 与 PostgreSQL(Windows 服务)保留运行.")
    print("")
    print("看门狗已暂停 (logs/watchdog-pause): 计划任务照常运行, 但每轮直接")
    print("跳过, 不会再把栈拉回。恢复方法:")
    print("    python scripts\\start_all.py   # 启动全栈并自动清除暂停标记")
    print("长期停机可再禁用计划任务:")
    print("    schtasks /Change /TN InfoAggregatorWatchdog /DISABLE")


if __name__ == "__main__":
    main()
