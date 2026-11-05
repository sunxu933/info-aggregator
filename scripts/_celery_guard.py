"""
Duplicate-process guard for celery worker/beat launchers.

Uses a PID file to track whether a celery process is already running.
When a launcher starts, it checks the PID file; if the recorded PID is
still alive AND still belongs to the expected celery role, the launch is
skipped. A PID that was reused by an unrelated program (e.g. svchost) is
detected via its command line and treated as stale.
"""
import locale
import msvcrt
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PID_DIR = SCRIPT_DIR.parent / "logs"
LAUNCH_LOCK_FILE = PID_DIR / "celery-launch.lock"

# Absolute path to Windows PowerShell (wmic is deprecated/absent on modern
# Windows, and "powershell" is often not on PATH for detached child processes).
_POWERSHELL_EXE = r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"

# Windows console tools emit text in the system code page (cp936 on this
# box). Decoding that with the wrong codec raises UnicodeDecodeError inside
# subprocess' reader thread, which silently truncates stdout -- the process
# list then comes back empty and every role looks "down". The snapshot must
# therefore never be decoded with a strict codec.
_CONSOLE_ENCODING = locale.getpreferredencoding(False) or "utf-8"

# Keep the helper invisible: no console window flashes up on a desktop.
CREATE_NO_WINDOW = 0x08000000

# Force PowerShell to write UTF-8 instead of the console code page, so the
# bytes are decodable no matter how the machine is configured.
_UTF8_PREFIX = "[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "


def _decode(raw: bytes) -> str:
    """Decode console output, replacing undecodable bytes instead of raising."""
    return raw.decode(_CONSOLE_ENCODING, errors="replace")


def _pid_file(role: str) -> Path:
    return PID_DIR / f"celery-{role}.pid"


def process_snapshot(timeout: float = 20.0) -> list[tuple[int, int, int, str]]:
    """One-shot snapshot of every running process: (pid, ppid, ticks, cmdline).

    A single PowerShell/WMI call is used instead of one call per role: the
    WMI provider on this box occasionally hangs, and a hung call froze the
    whole watchdog pass (observed: a pass stuck for minutes on
    ``Get-CimInstance``). One call means one risk, and a timeout means the
    caller degrades to the PID file instead of hanging forever.
    """
    ps = (
        _UTF8_PREFIX
        + "Get-CimInstance Win32_Process | ForEach-Object { "
        '"$($_.ProcessId)`t$($_.ParentProcessId)`t'
        "$([int64]([datetime]$_.CreationDate).Ticks)`t$($_.CommandLine)\" }"
    )
    try:
        result = subprocess.run(
            [_POWERSHELL_EXE, "-NoProfile", "-NonInteractive", "-Command", ps],
            capture_output=True, timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    rows: list[tuple[int, int, int, str]] = []
    for line in _decode(result.stdout or b"").splitlines():
        parts = line.rstrip("\r\n").split("\t", 3)
        if len(parts) < 3:
            continue
        pid_text, ppid_text, ticks_text = parts[0], parts[1], parts[2]
        cmdline = parts[3] if len(parts) > 3 else ""
        if pid_text.isdigit() and ppid_text.isdigit() and ticks_text.isdigit():
            rows.append((int(pid_text), int(ppid_text), int(ticks_text), cmdline))
    return rows


def find_role_pids(role: str, rows: list[tuple[int, int, int, str]] | None = None) -> list[tuple[int, int]]:
    """Return every live celery *worker group* of this role as (pid, ticks).

    A celery worker is two processes (the pythonw parent plus its billiard
    child), so a naive scan counts each worker twice and a naive "keep the
    newest" prune would tear a healthy worker apart. Only top-level
    processes are returned: a process whose parent is also a celery process
    of the same role is treated as its child.

    The creation timestamp is returned as UTC ticks (an integer) so callers
    can order processes reliably -- the localized ``CreationDate`` string is
    not lexicographically sortable.
    """
    if rows is None:
        rows = process_snapshot()
    matched = [
        (pid, ppid, ticks)
        for pid, ppid, ticks, cmdline in rows
        if _matches_role(cmdline, role)
    ]
    pids = {pid for pid, _, _ in matched}
    top = [(pid, ticks) for pid, ppid, ticks in matched if ppid not in pids]
    top.sort(key=lambda item: item[1])
    return top


def _matches_role(cmdline: str, role: str) -> bool:
    """True when a command line belongs to the given celery role.

    Only ASCII markers are used, so command lines containing non-ASCII
    paths (the project lives under a Chinese folder) still match.
    """
    low = cmdline.lower()
    if "celery" not in low:
        return False
    if role == "beat":
        # celery beat: contains 'beat' but is not a worker.
        return "beat" in low and "worker" not in low
    # 锚在 nodename 的 @ 上而不是前缀子串: hostname 形如 fetch@%h, 若只匹配
    # "hostname=fetch", --hostname=fetch2@%h 会被 role="fetch" 误认。
    # celery 的 nodename 一律以 @ 结尾, 短参数形式 -n fetch@%h 一并兼容。
    return f"hostname={role}@" in low or f"-n {role}@" in low


def kill_pids(pids: list[int]) -> int:
    """Kill the given PIDs (with their process tree). Returns how many."""
    killed = 0
    for pid in pids:
        try:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(pid)],
                capture_output=True, timeout=30,
                creationflags=CREATE_NO_WINDOW,
            )
            killed += 1
        except (OSError, subprocess.TimeoutExpired):
            continue
    return killed


def prune_extra(role: str) -> list[int]:
    """Keep at most one process per role; kill the older duplicates.

    Returns the list of killed PIDs. The newest process wins (highest
    creation ticks); the PID file is rewritten to point at it.
    """
    found = find_role_pids(role)
    if len(found) <= 1:
        return []
    found.sort(key=lambda item: item[1])  # creation ticks
    keep = found[-1]
    victims = [pid for pid, _ in found[:-1]]
    if victims:
        print(
            f"PRUNE: celery {role} has {len(found)} live processes; "
            f"keeping PID={keep[0]}, killing {victims}",
            file=sys.stderr,
        )
        kill_pids(victims)
        claim_pid(role, keep[0])
    return victims


def _pid_cmdline(pid: int) -> str | None:
    """Return the command line of a running PID (Windows), or None when no
    process with that PID exists or it exposes no command line."""
    try:
        result = subprocess.run(
            [_POWERSHELL_EXE, "-NoProfile", "-Command",
             f"(Get-CimInstance Win32_Process -Filter 'ProcessId={pid}').CommandLine"],
            capture_output=True, timeout=8,
            creationflags=CREATE_NO_WINDOW,
        )
    except Exception:
        return None
    out = _decode(result.stdout or b"").strip()
    return out or None


def claim_pid(role: str, pid: int) -> None:
    """Write the PID file after launching."""
    pf = _pid_file(role)
    PID_DIR.mkdir(parents=True, exist_ok=True)
    pf.write_text(str(pid))


@contextmanager
def launch_lock(timeout: float = 60.0) -> Iterator[bool]:
    """Cross-process lock serializing launcher check-then-spawn sections.

    The role guards in launch_worker.py / launch_beat.py are check-then-spawn:
    two launchers that both pass find_role_pids() before either spawn becomes
    visible would each start their own celery process (double beat = double
    schedule = double LLM billing). Holding this OS-level byte lock makes the
    whole check+spawn section atomic for every caller (start_all, watchdog,
    manual runs). The lock belongs to the file handle, so the kernel releases
    it when the holding process exits -- a crashed launcher cannot leave it
    stale, and the spawned (DETACHED, close_fds=True) celery child never
    inherits it.

    Callers WAIT for the lock (start_all launches worker-then-beat only 3s
    apart; giving up on a busy lock would leave beat unstarted, observed
    2026-11-05). Yields False only after ``timeout`` seconds -- treat that as
    "another launcher is stuck holding the lock" and skip.
    """
    PID_DIR.mkdir(parents=True, exist_ok=True)
    try:
        # The handle must outlive this block: it owns the byte lock, and the
        # finally below (or process death) is what releases it.
        handle = open(LAUNCH_LOCK_FILE, "a+b")  # noqa: SIM115 - intentional
    except OSError:
        # Lock file unusable (permissions?): degrade to unlocked behaviour
        # rather than blocking startup entirely.
        yield True
        return
    try:
        deadline = time.monotonic() + max(0.0, timeout)
        while True:
            try:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    yield False
                    return
                time.sleep(0.5)
        try:
            yield True
        finally:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        handle.close()
