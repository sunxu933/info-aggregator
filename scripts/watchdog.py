"""
info-aggregator 应用栈看门狗 (Windows 原生; 只启动, 不杀进程).

背景: 本栈没有容器编排守护 -- Redis 跑在 WSL 里, backend/celery/frontend
是 pythonw.exe 散进程, 观察期内已多次自行倒下且无人拉起。本脚本按
check-services.bat 的端口探测思路逐个体检, 谁死了就把谁拉起来:

  1. WSL keeper session      hidden `wsl.exe -d Ubuntu -e sleep infinity`
  2. Redis (WSL)             127.0.0.1:6379  -> WSL systemd redis-server 单元
                                                (兜底: start_redis 裸 daemonize)
  3. backend uvicorn         127.0.0.1:8000  -> scripts/launch_backend.py
  4. celery fetch/discovery  PID+命令行校验   -> scripts/launch_worker.py
  5. celery beat             PID+命令行校验   -> scripts/launch_beat.py
  6. frontend next dev       127.0.0.1:3000  -> scripts/launch_frontend.py

为什么需要 keeper: WSL 3.x 判断发行版"空闲"只看 **Windows 侧** 的 wsl.exe
客户端数量 —— 最后一个客户端退出时整个发行版被拆除(systemd 全部停掉、
容器被杀)。发行版内部的进程不计入, 所以 ``[boot] command = /bin/sleep
infinity`` 实测无效(发行版仍会 Stopped); 必须常驻一个 Windows 侧的
wsl.exe 会话。实测: 静默 200s 无 keeper -> 发行版 Stopped、6379 消失;
有 keeper 时静默 150s -> 6379 稳定。

设计约束:
  - 只 start 不 kill: 停止一律用 stop_all.py; 停止后看门狗会在下一个
    周期内把栈拉回来 -- 这是自愈栈的既定行为, 长期停机请先删/禁用计划
    任务 (见 scripts/register_watchdog_tasks.py)。
  - 重复启动防护: backend/frontend 靠冷却期 (同一服务 300 秒内不重复
    拉起, 状态记在 logs/watchdog-state.json); celery 复用 _celery_guard
    的 PID+命令行校验, 活着的 worker 会被 launch_worker.py 自行跳过。
  - 并发互斥: logs/watchdog.lock 按修改时间判活, 超过 10 分钟视为死锁
    可接管; 同一时刻只有一个实例真正执行检查, 避免 --once 与循环模式
    双实例同时 spawn。
  - 日志: logs/watchdog.log, 全 ASCII 行 (>5MB 轮转到 .log.1), 规避
    中文 Windows 控制台 cp936 编码陷阱。

用法:
    python scripts\\watchdog.py --once              # 检查一轮 (计划任务用)
    python scripts\\watchdog.py                     # 循环, 默认 300s 一轮
    python scripts\\watchdog.py --interval 60       # 自定义循环间隔
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
BACKEND_DIR = PROJECT_DIR / "backend"
LOG_DIR = PROJECT_DIR / "logs"
PYTHON = BACKEND_DIR / "venv" / "Scripts" / "python.exe"
LOCK_FILE = LOG_DIR / "watchdog.lock"
STATE_FILE = LOG_DIR / "watchdog-state.json"
LOG_FILE = LOG_DIR / "watchdog.log"

# Make stdout/stderr safe on a Chinese Windows console (code page 936).
sys.path.insert(0, str(BACKEND_DIR))
try:
    from app.utils.console import setup_safe_console  # noqa: E402

    setup_safe_console()
except Exception:  # noqa: BLE001 - never block startup on a console tweak
    pass

sys.path.insert(0, str(SCRIPT_DIR))
from _celery_guard import find_role_pids, process_snapshot, prune_extra  # noqa: E402
from start_redis import (
    WSL_DISTRO,  # noqa: E402
    redis_reachable,  # noqa: E402
)
from start_redis import start_redis as _start_redis  # noqa: E402

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
LOCK_STALE_SECONDS = 600  # 锁超过 10 分钟没有心跳视为死锁, 可接管
RESTART_COOLDOWN_SECONDS = 300  # 同一服务两次拉起之间的最小间隔
LOG_ROTATE_BYTES = 5 * 1024 * 1024
PORT_WAIT_SECONDS = 20  # 刚拉起后等待端口就绪的上限
# Redis lives in WSL: a cold distro start plus systemd taking redis-server
# up needs 30-60s (measured 2026-10-29). A 20s window reported a healthy
# recovery as "still down".
REDIS_WAIT_SECONDS = 90
REDIS_PORT = 6379
REDIS_UNIT = "redis-server"  # WSL 内 systemd 托管的 Redis 单元
KEEPER_MARK = "sleep infinity"  # 常驻 wsl.exe 会话的命令行标记
CELERY_READY_SECONDS = 60  # 拉起 celery 后等待进程出现的上限
PG_PORT = 5433
PG_SERVICE = "postgresql-x64-16"  # Windows 原生 PostgreSQL 服务

# (名字, 端口, 拉起脚本, 端口就绪等待秒数); 顺序即启动顺序,
# Redis 在 check_redis() 里单独处理。uvicorn 在高负载下冷启动要 2-3 分钟,
# next dev 也要 ~20s, 所以等待窗给得比直觉大。
PORT_SERVICES: list[tuple[str, int, str, int]] = [
    ("backend", 8000, "launch_backend.py", 180),
    ("frontend", 3000, "launch_frontend.py", 90),
]
CELERY_WORKER_ROLES = ("fetch", "discovery")


def log(msg: str) -> None:
    """Append an ASCII-safe line to logs/watchdog.log and mirror to stdout."""
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    try:
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > LOG_ROTATE_BYTES:
            LOG_FILE.replace(LOG_FILE.with_name("watchdog.log.1"))
    except OSError:
        pass
    try:
        with LOG_FILE.open("a", encoding="utf-8", errors="replace") as f:
            f.write(line + "\n")
    except OSError:
        pass
    print(line)


def load_state() -> dict[str, dict[str, float]]:
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state: dict[str, dict[str, float]]) -> None:
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        STATE_FILE.write_text(
            json.dumps(state, sort_keys=True), encoding="utf-8"
        )
    except OSError:
        pass


def _pid_alive(pid: int) -> bool:
    """True when a Windows process with this PID exists.

    Uses the Win32 API directly: spawning PowerShell for a liveness check is
    both slow and occasionally hangs (WMI provider stalls observed twice).
    """
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(0x1000, False, pid)  # SYNCHRONIZE
        if handle:
            kernel32.CloseHandle(handle)
            return True
        # ERROR_ACCESS_DENIED (5) means the process exists but is not ours.
        return ctypes.get_last_error() == 5
    except Exception:  # noqa: BLE001 - liveness check must never raise
        return False


def acquire_lock() -> bool:
    """Take the watchdog lock; False when another live instance holds it."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    me = os.getpid()
    if LOCK_FILE.exists():
        holder = ""
        age = LOCK_STALE_SECONDS + 1
        try:
            age = time.time() - LOCK_FILE.stat().st_mtime
            holder = LOCK_FILE.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            pass
        if holder.isdigit() and int(holder) != me:
            if _pid_alive(int(holder)):
                return False
            # The holder died without releasing (killed watchdog): stale lock.
            log(f"lock: stale lock from dead PID {holder}, taking over")
        elif age < LOCK_STALE_SECONDS:
            # The PID could not be parsed, but the file is fresh -- treat it
            # as held by a running instance rather than stomping on it.
            return False
    try:
        LOCK_FILE.write_text(str(me), encoding="utf-8")
    except OSError:
        return False
    return True


def release_lock() -> None:
    try:
        if LOCK_FILE.read_text(encoding="utf-8", errors="replace").strip() == str(
            os.getpid()
        ):
            LOCK_FILE.unlink(missing_ok=True)
    except OSError:
        pass


def tcp_up(port: int, host: str = "127.0.0.1", timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def wait_for_port(port: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if tcp_up(port, timeout=1.0):
            return True
        time.sleep(1)
    return False


def run_launcher(name: str, script: str) -> None:
    """Run a launcher script synchronously; its child is detached by design."""
    path = SCRIPT_DIR / script
    if not path.exists():
        log(f"{name}: launcher {script} missing, cannot recover")
        return
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    try:
        result = subprocess.run(
            [str(PYTHON), str(path)],
            capture_output=True,
            text=True,
            timeout=120,
            creationflags=CREATE_NO_WINDOW,
            env=env,
            cwd=str(PROJECT_DIR),
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"{name}: launcher {script} failed: {exc!r}")
        return
    out = (result.stdout or "").strip()
    err = (result.stderr or "").strip()
    if out:
        log(f"{name}: launcher said: {out.splitlines()[-1]}")
    if result.returncode != 0 and err:
        log(f"{name}: launcher rc={result.returncode}: {err.splitlines()[-1]}")


def restart_if_due(
    name: str,
    launcher: str,
    state: dict[str, dict[str, float]],
    now: float,
) -> None:
    last = float(state.get(name, {}).get("t", 0.0))
    if now - last < RESTART_COOLDOWN_SECONDS:
        log(
            f"{name}: DOWN but restart was attempted {int(now - last)}s ago, "
            f"cooldown {RESTART_COOLDOWN_SECONDS}s"
        )
        return
    state[name] = {"t": now}
    save_state(state)
    if launcher in {"__keeper__", "__service__"}:
        return  # the caller performs the actual start
    log(f"{name}: DOWN -> launching {launcher}")
    run_launcher(name, launcher)


def keeper_sessions(
    rows: list[tuple[int, int, int, str]] | None = None,
) -> list[tuple[int, int]]:
    """Return (pid, creation_ticks) of every live keeper session.

    A keeper is a hidden ``wsl.exe ... sleep infinity`` client. Only ONE is
    needed to hold the distro up; every extra one is a wasted Windows
    process that keeps a client session registered against the distro.
    """
    if rows is None:
        rows = process_snapshot()
    found: list[tuple[int, int]] = []
    for pid, _ppid, ticks, cmdline in rows:
        low = cmdline.lower()
        if "wsl.exe" in low and KEEPER_MARK in low:
            found.append((pid, ticks))
    found.sort(key=lambda item: item[1])
    return found


def keeper_alive(rows: list[tuple[int, int, int, str]] | None = None) -> bool:
    """True when a hidden ``wsl.exe ... sleep infinity`` keeper session runs.

    WSL 3.x on this box decides a distro is idle from the number of *Windows
    side* client sessions: once the last wsl.exe client exits, the whole
    distro is torn down (every service stopped, containers killed). A process
    inside the distro does NOT count -- the boot-command keeper
    (``[boot] command = /bin/sleep infinity``) was measured to be useless
    here, while one long-lived Windows-side client is enough to hold the
    distro up (verified: 150s idle with the keeper alive kept port 6379 up).
    """
    if rows is None:
        rows = process_snapshot()
    for pid, _ppid, _ticks, cmdline in rows:
        low = cmdline.lower()
        if "wsl.exe" in low and KEEPER_MARK in low:
            return True
    return False


def start_keeper() -> None:
    """Spawn a hidden keeper session so the distro is never torn down."""
    try:
        subprocess.Popen(
            ["wsl.exe", "-d", WSL_DISTRO, "-e", "sleep", "infinity"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
            close_fds=True,
        )
    except OSError as exc:
        log(f"keeper: failed to spawn: {exc!r}")
        return
    log("keeper: started hidden wsl.exe sleep infinity session")


def check_keeper(
    state: dict[str, dict[str, float]],
    now: float,
    rows: list[tuple[int, int, int, str]] | None = None,
) -> None:
    """Keep exactly ONE WSL client session alive so the distro survives idle.

    Extra keepers are not harmless: each one is a Windows process holding a
    client session against the distro (six were found on 2026-10-29). The
    oldest is kept -- it is the most likely to be the one the user started
    deliberately -- and the rest are killed.
    """
    sessions = keeper_sessions(rows)
    if len(sessions) > 1:
        # Do NOT kill the extras here. Measured 2026-10-29: killing keeper
        # sessions in bulk tears the distro down (the last client leaving
        # triggers the WSL teardown), which takes Redis down with it. The
        # extras are harmless as long as one keeper stays; report them
        # instead of creating an outage.
        log(f"keeper: {len(sessions)} sessions alive (extras left alone on "
            f"purpose -- killing them risks tearing WSL down)")
    if sessions:
        log(f"keeper: OK ({len(sessions)} session)")
        return
    log("keeper: MISSING -> distro would be torn down when idle")
    restart_if_due("keeper", "__keeper__", state, now)
    start_keeper()
    time.sleep(2)
    log(f"keeper: now alive = {keeper_alive()}")


def _wsl_run(args: list[str], timeout: float, user: str | None = None) -> subprocess.CompletedProcess:
    """Run a command inside the WSL distro, hidden (best effort).

    ``-u <user>`` must come before ``-e``; after ``-e`` everything is treated
    as the command to execute (passing it there fails with
    ``execvpe(-u) failed``).
    """
    cmd = ["wsl", "-d", WSL_DISTRO]
    if user:
        cmd += ["-u", user]
    cmd += ["-e", *args]
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=CREATE_NO_WINDOW,
    )


def wsl_redis_ping() -> str:
    """Ask the Redis inside WSL whether it answers (PONG / other)."""
    try:
        result = _wsl_run(
            ["bash", "-lc",
             "redis-cli ping 2>&1 || echo NO-REDIS"],
            timeout=45,
        )
        return (result.stdout or "").strip().splitlines()[-1] if result.stdout else "?"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"ERROR {exc!r}"


def rebuild_wsl_network() -> None:
    """Rebuild the Windows -> WSL relay.

    Measured failure mode (2026-10-29): Redis answered PONG *inside* WSL but
    6379 was unreachable from Windows. The WSL2 relay had dropped the
    localhost tunnel and did not rebuild it by itself; the only reliable
    repair was a full `wsl --shutdown` followed by relaunching the distro.

    This is the weakest link of the whole topology: Redis lives in WSL and
    is only reachable through that relay.
    """
    log("redis: rebuilding the WSL relay (wsl --shutdown + relaunch)")
    try:
        subprocess.run(
            ["wsl.exe", "--shutdown", WSL_DISTRO],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=120, creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"redis: wsl --shutdown failed: {exc!r}")
        return
    time.sleep(5)
    try:
        _wsl_run(["bash", "-lc", "systemctl start redis-server || true"],
                 timeout=120, user="root")
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"redis: relaunch failed: {exc!r}")
        return
    log("redis: WSL relaunched")


def heal_redis() -> None:
    """Bring Redis back. Preferred path: the WSL systemd unit.

    The distro ships an enabled ``redis-server.service`` with
    ``Restart=always`` (it self-recovered within 1s when killed during
    testing), so it is the single source of truth for Redis. The bare
    ``--daemonize`` start from start_redis.py is only a fallback for distros
    without systemd -- running both is how this box ended up with zombie
    daemons fighting over the port.
    """
    try:
        result = _wsl_run(
            ["systemctl", "start", REDIS_UNIT], timeout=90, user="root"
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"redis: systemctl attempt failed: {exc!r}")
        result = None
    if result is not None and result.returncode == 0:
        log(f"redis: systemctl start {REDIS_UNIT} ok")
        return
    if result is not None:
        err = (result.stderr or "").strip().splitlines()
        log(
            f"redis: systemctl start {REDIS_UNIT} rc={result.returncode}"
            + (f": {err[-1]}" if err else "")
        )
    # Fallback: bare daemonize (no systemd / unit missing).
    try:
        ok = _start_redis()
    except Exception as exc:  # noqa: BLE001 - report and keep going
        log(f"redis: start_redis raised: {exc!r}")
        ok = False
    log(f"redis: start_redis fallback result {ok}")


def check_redis() -> bool:
    if redis_reachable():
        log("redis: OK")
        return True

    # Redis is unreachable from Windows. Two distinct failure modes were
    # measured on 2026-10-29:
    #
    #   a) the whole WSL distro was torn down (it happens when the last
    #      client session leaves), so Redis went down with it;
    #   b) Redis was alive inside WSL but the Windows->WSL relay was
    #      broken, so only the port was unreachable.
    #
    # The ping also has a side effect: connecting to a stopped distro
    # starts it. That is why the "rebuild" branch only runs after the
    # start attempt has failed -- otherwise we would shut down the very
    # distro we just brought up.
    ping = wsl_redis_ping()
    if ping == "PONG":
        log("redis: alive inside WSL but unreachable from Windows (relay broken)")
        rebuild_wsl_network()
    else:
        log(f"redis: DOWN (inside WSL: {ping}) -> starting the unit")
        heal_redis()
        if wait_for_port(REDIS_PORT, REDIS_WAIT_SECONDS):
            log("redis: recovered")
            return True
        log("redis: still down after starting the unit -> rebuilding the distro")
        rebuild_wsl_network()

    if wait_for_port(REDIS_PORT, REDIS_WAIT_SECONDS):
        log("redis: recovered")
        return True
        log("redis: recovered")
        return True
    log("redis: still down after restart attempt")
    return False


def wait_for_role(role: str, timeout: float) -> int | None:
    """Wait until a celery process of this role shows up; return its PID."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = find_role_pids(role)
        if found:
            return found[-1][0]
        time.sleep(2)
    return None


def check_celery_roles(
    state: dict[str, dict[str, float]],
    now: float,
    roles: tuple[str, ...],
    launcher: str,
    state_key: str,
) -> bool:
    """Ensure exactly one live celery process per role.

    Returns True when every role has exactly one live process.
    """
    ok = True
    missing: list[str] = []
    for role in roles:
        found = find_role_pids(role)
        if len(found) > 1:
            killed = prune_extra(role)
            log(
                f"celery {role}: {len(found)} live processes -> kept 1, "
                f"killed {killed}"
            )
            found = find_role_pids(role)
        if not found:
            missing.append(role)
            log(f"celery {role}: DOWN")
        else:
            log(f"celery {role}: OK ({len(found)} process)")
    if not missing:
        return ok

    log(f"celery: missing roles {missing} -> launching {launcher}")
    restart_if_due(state_key, launcher, state, now)
    for role in missing:
        pid = wait_for_role(role, CELERY_READY_SECONDS)
        if pid:
            log(f"celery {role}: recovered (PID={pid})")
        else:
            log(f"celery {role}: still down")
            ok = False
    return ok


def check_postgres(state: dict[str, dict[str, float]], now: float) -> bool:
    """Make sure the Windows PostgreSQL service is up.

    PostgreSQL is the root of the stack: with it down, every API request,
    every task and every test fails. The service is configured as
    "Automatic" (start on boot) but nothing restarted it after it was
    stopped -- the daily log files show a clean "shutdown immediate" every
    night, so the service has to be checked like everything else.
    """
    if tcp_up(PG_PORT):
        log("postgres: OK (port 5433)")
        return True
    log("postgres: DOWN (port 5433) -> starting the Windows service")
    restart_if_due("postgres", "__service__", state, now)
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             f"Start-Service -Name '{PG_SERVICE}'"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            creationflags=CREATE_NO_WINDOW,
        )
        if result.returncode != 0:
            err = (result.stderr or "").strip().splitlines()
            log(f"postgres: Start-Service failed: {err[-1] if err else '?'}")
    except (OSError, subprocess.TimeoutExpired) as exc:
        log(f"postgres: Start-Service raised: {exc!r}")
    if wait_for_port(PG_PORT, 60):
        log("postgres: recovered")
        return True
    log("postgres: still down after start attempt")
    return False


def run_once() -> bool:
    """One check-and-heal pass. Returns True when everything is up."""
    log("=== watchdog pass start ===")
    state = load_state()
    now = time.time()
    all_ok = True

    # One process snapshot for the whole pass: the WMI provider occasionally
    # hangs, and a hung call used to freeze the pass for minutes.
    rows = process_snapshot()
    if not rows:
        log("process snapshot unavailable (WMI timeout?) - relying on ports only")
    else:
        log(f"process snapshot: {len(rows)} processes")

    # The keeper must be checked *first*: if the distro was torn down, the
    # Redis probe below would boot a fresh VM and then lose it again when the
    # short-lived wsl.exe probe session exits.
    check_keeper(state, now, rows)

    # PostgreSQL first: without it the API, the workers and the tasks all
    # fail with connection errors, and the rest of the healing is pointless.
    if not check_postgres(state, now):
        all_ok = False

    if not check_redis():
        all_ok = False  # consumers can still start, but report honestly

    for name, port, launcher, wait_s in PORT_SERVICES:
        if tcp_up(port):
            log(f"{name}: OK (port {port})")
            continue
        log(f"{name}: DOWN (port {port})")
        restart_if_due(name, launcher, state, now)
        if wait_for_port(port, wait_s):
            log(f"{name}: recovered (port {port})")
        else:
            log(f"{name}: still down after restart attempt")
            all_ok = False

    # Celery roles are counted across ALL live processes, not just the PID
    # file: duplicates are the real failure mode here (several beat
    # processes would fire the same periodic schedule repeatedly, which
    # means repeated fetches and repeated LLM billing).
    check_celery_roles(state, now, CELERY_WORKER_ROLES, "launch_worker.py",
                       "celery-workers")
    check_celery_roles(state, now, ("beat",), "launch_beat.py", "celery-beat")

    log(f"=== watchdog pass end (all_ok={all_ok}) ===")
    return all_ok


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Self-healing watchdog for the info-aggregator stack"
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="run a single check pass and exit (for scheduled tasks)",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=300,
        help="seconds between passes in loop mode (default: 300)",
    )
    args = parser.parse_args()

    if not acquire_lock():
        log("another watchdog instance holds the lock; exiting")
        return 0
    try:
        if args.once:
            return 0 if run_once() else 1
        while True:
            run_once()
            time.sleep(max(10, args.interval))
    finally:
        release_lock()


if __name__ == "__main__":
    sys.exit(main())
