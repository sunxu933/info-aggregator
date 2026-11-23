"""
info-aggregator 应用栈看门狗 (Windows 原生; 只启动, 不杀进程).

背景: 本栈没有容器编排守护 -- backend/celery/frontend 是 pythonw.exe 散进程,
观察期内已多次自行倒下且无人拉起。本脚本按 check-services.bat 的端口探测
思路逐个体检, 谁死了就把谁拉起来:

  1. Redis (Memurai 服务)      127.0.0.1:6379  -> Windows 服务 Memurai
  2. PostgreSQL (Windows 服务) 127.0.0.1:5433  -> Windows 服务 postgresql-x64-16
  3. 应用真正连的那个数据库      backend/.env 的 DATABASE_URL -> 见下
  4. backend uvicorn          127.0.0.1:8000  -> scripts/launch_backend.py
  5. celery fetch/discovery   PID+命令行校验   -> scripts/launch_worker.py
  6. celery beat              PID+命令行校验   -> scripts/launch_beat.py
  7. frontend                 127.0.0.1:3000  -> scripts/launch_frontend.py

**第 3 项是 2026-11-23 补上的**: 生产库在自有 CVM (134.175.247.82:5432) 上,
而本机 5433 只是它的本地副本。11-22 17:45 起 CVM 完全不可达, 看门狗却因为
"本机 5433 好好的"连续 24 小时报 all_ok=True, 采集全停也没有人知道。
只查"某个 postgres 在跑"是不够的, 必须查**应用配置里那个**库。

**本栈已完全不依赖 WSL**。Redis 于 2026-10-29 从 WSL 迁到 Windows 原生
Memurai (D:\\Memurai); PostgreSQL 一直是 Windows 服务; 应用进程全是
Windows 原生。此前最脆弱的那条链已经断了:

    Redis 断 -> backend/celery 断连 -> 最后一个 WSL 客户端离开
             -> 发行版被拆除 -> Redis 再无人拉起 -> 死循环

2026-10-31 起 WSL keeper 会话也从看门狗里移除(见下),本脚本不再连接
WSL,连体检脚本 runtime_health.py 也不再探测发行版内部 —— 因为任何
`wsl -d ...` 调用都会把发行版重新拉起来,等于一个隐形的 keeper。

设计约束:
  - 只 start 不 kill: 停止一律用 stop_all.py; stop_all 会写
    logs/watchdog-pause 暂停自愈 (每轮直接跳过, 不再把栈拉回),
    start_all 清除该标记恢复自愈。长期停机仍可禁用计划任务
    (见 scripts/register_watchdog_tasks.py)。
  - 重复启动防护: backend/frontend 靠冷却期 (同一服务 300 秒内不重复
    拉起, 状态记在 logs/watchdog-state.json); celery 复用 _celery_guard
    的 PID+命令行校验, 活着的 worker 会被 launch_worker.py 自行跳过。
  - 并发互斥: logs/watchdog.lock 用 msvcrt 字节锁 (锁属于文件句柄, 进程
    退出/崩溃时由内核自动释放, 不会留下需要判活接管的死锁); 同一时刻只
    有一个实例真正执行检查, 避免 --once 与循环模式双实例同时 spawn。
  - 单轮熔断: 一轮检查有硬性时限 (PASS_TIMEOUT_SECONDS)。WMI/PowerShell
    调用曾经把整轮卡死, 计划任务随后报"已有实例在运行", 之后每一轮都被
    跳过 -- 整个看门狗就此静默失灵。现在超时即自杀: 进程一死内核立刻
    释放字节锁, 下一轮畅通无阻。
  - 单项隔离: 任何一项检查抛异常只记录不中断整轮, 避免一个坏检查饿死
    其它组件的自愈。
  - 日志: logs/watchdog.log, 全 ASCII 行 (>5MB 轮转到 .log.1), 规避
    中文 Windows 控制台 cp936 编码陷阱。

用法:
    python scripts\\watchdog.py --once              # 检查一轮 (计划任务用)
    python scripts\\watchdog.py                     # 循环, 默认 300s 一轮
    python scripts\\watchdog.py --interval 60       # 自定义循环间隔
"""
from __future__ import annotations

import argparse
import contextlib
import json
import msvcrt
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
BACKEND_DIR = PROJECT_DIR / "backend"
LOG_DIR = PROJECT_DIR / "logs"
PYTHON = BACKEND_DIR / "venv" / "Scripts" / "python.exe"
LOCK_FILE = LOG_DIR / "watchdog.lock"
STATE_FILE = LOG_DIR / "watchdog-state.json"
PAUSE_FILE = LOG_DIR / "watchdog-pause"
LOG_FILE = LOG_DIR / "watchdog.log"

# Make stdout/stderr safe on a Chinese Windows console (code page 936).
sys.path.insert(0, str(BACKEND_DIR))
try:
    from app.utils.console import setup_safe_console  # noqa: E402

    setup_safe_console()
except Exception:  # noqa: BLE001 - never block startup on a console tweak
    pass

sys.path.insert(0, str(SCRIPT_DIR))
from _celery_guard import (  # noqa: E402
    _POWERSHELL_EXE,
    find_role_pids,
    launch_lock,
    process_snapshot,
    prune_extra,
)
from db_endpoint import (  # noqa: E402
    configured_url,
    describe_target,
    is_local,
    probe_database,
)
from start_redis import (  # noqa: E402
    MEMURAI_SERVICE,
    redis_ping,
    service_action,
    service_state,
)

# The stack itself no longer needs WSL for anything (Redis is a Windows
# service, PostgreSQL is a Windows service, the app processes are native).
# The watchdog therefore never invokes wsl.exe: such a call would START the
# distro, which is exactly the implicit keeper this project no longer wants.

CREATE_NO_WINDOW = 0x08000000
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
RESTART_COOLDOWN_SECONDS = 300  # 同一服务两次拉起之间的最小间隔
LOG_ROTATE_BYTES = 5 * 1024 * 1024
PORT_WAIT_SECONDS = 20  # 刚拉起后等待端口就绪的上限
# Memurai is a Windows service: it answers in well under a second. The window
# is generous because the scheduler may also be busy starting the next pass.
REDIS_WAIT_SECONDS = 45
PASS_TIMEOUT_SECONDS = 240  # 单轮硬时限; 超时即自杀 (见模块 docstring)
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


def _ascii_safe(text: str) -> str:
    """Replace non-ASCII characters so the log stays byte-safe on cp936.

    Database errors come back in the server's own locale (PostgreSQL on a
    Chinese Windows box answers in GBK-flavoured Chinese), and the log file
    is contractually ASCII-only.
    """
    return text.encode("ascii", errors="replace").decode("ascii")


def log(msg: str) -> None:
    """Append an ASCII-safe line to logs/watchdog.log and mirror to stdout."""
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {_ascii_safe(msg)}"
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


# acquire_lock 成功后持有的句柄: 它是 watchdog.lock 字节锁的真正载体,
# 必须活到 release_lock (或进程退出, 由内核自动释放)。
_LOCK_HANDLE = None


def acquire_lock() -> bool:
    """Take the watchdog lock; False when another live instance holds it.

    旧实现是"读 PID -> 判活 -> 覆写文件"三步, 步骤之间另一个实例可以插进
    来, 两个实例都认为自己拿到了锁 (TOCTOU)。现改为 msvcrt 字节锁 (与
    _celery_guard.launch_lock 同型): 同一时刻只有一个进程能锁上同一个字节;
    锁属于文件句柄, 进程退出/崩溃时内核自动释放, 不可能留下需要按修改
    时间判活接管的死锁。保持"计划任务重叠触发时第二个实例立即退出"的
    既有语义 (不等待, 拿不到就 False)。
    """
    global _LOCK_HANDLE
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        # 句柄必须活到 release_lock: 它才是字节锁的真正载体 (进程死亡时
        # 内核关句柄即释放)。SIM115: 有意跨函数持有, 不在此处关闭。
        handle = open(LOCK_FILE, "a+b")  # noqa: SIM115 - intentional
    except OSError:
        return False
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        # 已有实例持锁 (或锁文件不可锁): 立即退让。
        handle.close()
        return False
    # 锁文件里写 PID 仅为运维肉眼排查, 锁本身不依赖文件内容。
    try:
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()).encode("ascii"))
        handle.flush()
    except OSError:
        pass
    _LOCK_HANDLE = handle
    return True


def release_lock() -> None:
    """Release the watchdog lock (unlock + close; 锁文件保留不删)."""
    global _LOCK_HANDLE
    handle = _LOCK_HANDLE
    _LOCK_HANDLE = None  # 先清引用, release 幂等 (重复调用无事可做)。
    if handle is None:
        return  # 没拿过锁 (acquire 失败/未调用), 无事可做。
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    try:
        handle.close()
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
    if launcher == "__service__":
        return  # the caller performs the actual start
    log(f"{name}: DOWN -> launching {launcher}")
    run_launcher(name, launcher)


def heal_redis(state: dict[str, dict[str, float]], now: float) -> None:
    """Bring Redis back by (re)starting the Memurai Windows service.

    Memurai Developer Edition shuts itself down after 10 days and the
    Windows service has no automatic restart configured, so this path is
    not theoretical -- it is the normal way the stack recovers.

    A service that is "Running" but does not answer is stuck, so it gets a
    Restart instead of a Start (Start on a running service is a no-op and
    would silently leave Redis down).
    """
    restart_if_due("redis", "__service__", state, now)
    current = service_state(MEMURAI_SERVICE)
    if current == "NotInstalled":
        log(f"redis: service {MEMURAI_SERVICE} is not installed - cannot heal")
        return
    if current == "Unknown":
        log(f"redis: cannot read the state of service {MEMURAI_SERVICE}")
        return

    action = "Restart" if current == "Running" else "Start"
    rc, err = service_action(action, MEMURAI_SERVICE)
    if rc != 0:
        log(f"redis: {action}-Service failed: {err or '?'}")
        return
    log(f"redis: {action}-Service {MEMURAI_SERVICE} issued (state was {current})")


def check_redis(state: dict[str, dict[str, float]], now: float) -> bool:
    """Check that Redis really answers, not just that the port is open.

    A plain TCP connect is only a port probe: the old WSL relay accepted
    connections while never answering, which looked healthy to a port
    probe and hung every real command until its socket timeout. A real RESP
    PING is the only check that tells the truth.
    """
    reply = redis_ping()
    if reply == "PONG":
        log("redis: OK (PONG)")
        return True

    log(f"redis: DOWN (PING -> {reply}) -> healing the {MEMURAI_SERVICE} service")
    heal_redis(state, now)

    deadline = time.monotonic() + REDIS_WAIT_SECONDS
    while time.monotonic() < deadline:
        if redis_ping() == "PONG":
            log("redis: recovered")
            return True
        time.sleep(2)
    log("redis: still down after the service restart")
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
            # prune_extra 内部是"杀旧留新 + 改写 PID 文件"的 check-then-act,
            # 与 launcher 的 check-then-spawn 共用竞态窗口 (launcher 刚 spawn
            # 的进程可能在这里被当成重复杀掉)。必须持同一把 launch_lock 才能
            # 动手; 锁忙 (30s 内没等到, 即有 launcher 卡住) 时跳过本轮,
            # 留到下一轮再收。
            killed = []
            with launch_lock(timeout=30) as locked:
                if locked:
                    killed = prune_extra(role)
            if locked:
                log(
                    f"celery {role}: {len(found)} live processes -> kept 1, "
                    f"killed {killed}"
                )
            else:
                log(f"celery {role}: launch lock busy, prune deferred")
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
        log("postgres: local copy OK (port 5433)")
        return True
    log("postgres: local copy DOWN (port 5433) -> starting the Windows service")
    restart_if_due("postgres", "__service__", state, now)
    try:
        # 计划任务拉起看门狗时 PATH 可能缺失, 裸 "powershell" 会直接
        # FileNotFoundError: 一律用 _celery_guard 的绝对路径常量。
        result = subprocess.run(
            [_POWERSHELL_EXE, "-NoProfile", "-NonInteractive", "-Command",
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


def check_database_endpoint(state: dict[str, dict[str, float]], now: float) -> bool:
    """Check the database the APPLICATION is actually configured to use.

    2026-11-23: the production CVM (134.175.247.82:5432) went unreachable at
    17:45 and stayed that way for ~24 hours without a single alarm, because
    the watchdog only probed the LOCAL PostgreSQL (127.0.0.1:5433) -- which
    was perfectly healthy -- while the application was actually talking to
    the dead CVM. Every fetch round failed with "cannot access network
    location" and the monitoring dashboard showed a green database.

    Probing the configured DATABASE_URL closes that hole. It cannot heal a
    remote instance (no SSH, no cloud credentials on this box), so all it
    does is make the outage visible in logs/watchdog.log every 5 minutes.
    For a local endpoint the postgres service restart above is the fix.
    """
    url = configured_url()
    if not url:
        log("database: FAIL - DATABASE_URL is not configured")
        return False

    endpoint = describe_target(url)
    result = probe_database(url, timeout=8)
    if result["ok"]:
        log(f"database: OK ({endpoint}, {result['detail']})")
        return True

    kind = "local" if is_local(url) else "remote"
    log(f"database: FAIL ({endpoint}, {kind}) - {result['detail']}")
    if kind == "local":
        log("database: local endpoint unhealthy -> restarting the PG service")
        restart_if_due("postgres", "__service__", state, now)
    else:
        log(
            "database: remote endpoint unreachable - the watchdog cannot "
            "restart it, the instance has to be brought back by hand"
        )
    return False


@contextlib.contextmanager
def guard(label: str):
    """Isolate one check so a broken probe cannot starve the whole pass."""
    try:
        yield
    except Exception as exc:  # noqa: BLE001 - report and keep going
        log(f"{label}: check raised {exc!r}")


def _enforce_pass_budget(started: float) -> None:
    """Hard-abort a pass that overruns its budget.

    A hung WMI/PowerShell call used to freeze the watchdog for good: the
    scheduled task then refused every later run with "an instance is already
    running" and the whole stack lost its protection without a word in the
    log. Dying on purpose turns that into a visible, recoverable failure --
    the watchdog lock is a byte lock owned by this process' file handle, so
    the kernel releases it the moment the process dies and the next run
    proceeds without any stale-takeover logic.
    """
    while True:
        time.sleep(5)
        elapsed = time.monotonic() - started
        if elapsed > PASS_TIMEOUT_SECONDS:
            log(
                f"watchdog: pass exceeded the {PASS_TIMEOUT_SECONDS}s budget "
                f"-> aborting (PID {os.getpid()})"
            )
            os._exit(3)


def run_once() -> bool:
    """One check-and-heal pass. Returns True when everything is up."""
    if PAUSE_FILE.exists():
        # stop_all.py writes this flag: while it (or a deliberate
        # maintenance stop) holds, healing must not resurrect the stack.
        log("paused: logs/watchdog-pause present - skipping pass")
        return True
    log("=== watchdog pass start ===")
    budget = threading.Thread(
        target=_enforce_pass_budget, args=(time.monotonic(),), daemon=True
    )
    budget.start()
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

    # PostgreSQL first: without it the API, the workers and the tasks all
    # fail with connection errors, and the rest of the healing is pointless.
    with guard("postgres"):
        if not check_postgres(state, now):
            all_ok = False

    with guard("redis"):
        if not check_redis(state, now):
            all_ok = False  # consumers can still start, but report honestly

    # The database the application is CONFIGURED to use -- not merely "some
    # postgres is running". A remote production instance that is down must
    # not be masked by a healthy local copy.
    with guard("database"):
        if not check_database_endpoint(state, now):
            all_ok = False

    for name, port, launcher, wait_s in PORT_SERVICES:
        with guard(name):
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
    with guard("celery"):
        if not check_celery_roles(state, now, CELERY_WORKER_ROLES,
                                  "launch_worker.py", "celery-workers"):
            all_ok = False  # 与 postgres/backend/frontend 同口径如实上报
    with guard("celery-beat"):
        if not check_celery_roles(state, now, ("beat",), "launch_beat.py",
                                  "celery-beat"):
            all_ok = False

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
