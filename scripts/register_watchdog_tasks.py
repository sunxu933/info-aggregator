"""
Register the Windows scheduled tasks that keep the info-aggregator stack
alive (idempotent: /F overwrites existing definitions).

  InfoAggregatorWatchdog        every 5 minutes   -> scripts/watchdog.py --once
                                   + at system boot (does not need a logon)
  InfoAggregatorWatchdogLogon   at user logon     -> scripts/watchdog.py --once

Both run as S4U (``Run whether user is logged on or not``, no stored
password), so they fire even with nobody logged on and never flash a
console window in the user's session -- the previous InteractiveToken
registration popped a visible python.exe console every 5 minutes.
The watchdog brings up Redis (Memurai), PostgreSQL, backend, celery and
frontend, so one task per trigger point is enough. S4U runs the process in
session 0 with no desktop access; the watchdog only does local TCP checks,
``Start-Service`` and process listing, so that restriction is harmless.

The task is registered from an XML template instead of the ``schtasks /SC``
shorthand, because the shorthand cannot express the settings that decide
whether the watchdog runs at all:

  DisallowStartIfOnBatteries   the shorthand leaves this ON. The machine
                                runs on battery often, so the task simply
                                never fired again -- the whole stack lost
                                its protection silently.
  StopIfGoingOnBatteries       same story: switching to battery stopped the
                                running task.
  IdleSettings/StopOnIdleEnd   the shorthand leaves this ON, so the task was
                                stopped after 10 minutes of idle input --
                                exactly when a self-healing stack matters
                                most.
  RunLevel=HighestAvailable    the watchdog has to start Windows services
                                (Memurai, PostgreSQL); a least-privilege
                                token cannot do that.
  ExecutionTimeLimit           a hung pass must be killed by the scheduler
                                instead of blocking every later run with
                                "an instance is already running".

Uninstall:
    schtasks /Delete /TN InfoAggregatorWatchdog /F
    schtasks /Delete /TN InfoAggregatorWatchdogLogon /F

Usage:
    backend\\venv\\Scripts\\python.exe scripts\\register_watchdog_tasks.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
PYTHON = PROJECT_DIR / "backend" / "venv" / "Scripts" / "python.exe"
WATCHDOG = SCRIPT_DIR / "watchdog.py"

# Make stdout safe on a Chinese Windows console (schtasks prints localized text).
sys.path.insert(0, str(PROJECT_DIR / "backend"))
try:
    from app.utils.console import setup_safe_console  # noqa: E402

    setup_safe_console()
except Exception:  # noqa: BLE001 - never block on a console tweak
    pass

TASK_WATCHDOG = "InfoAggregatorWatchdog"
TASK_LOGON = "InfoAggregatorWatchdogLogon"
INTERVAL = "PT5M"  # every 5 minutes
EXECUTION_TIME_LIMIT = "PT10M"  # hard cap for a single pass


def current_user_sid() -> str:
    """Return the SID of the user running this script."""
    result = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value"],
        capture_output=True, timeout=30,
    )
    sid = (result.stdout or b"").decode("utf-8", errors="replace").strip()
    return sid or "S-1-5-21-3674171633-3280118193-900249947-1204"


def _task_xml(trigger_xml: str, sid: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>info-aggregator</Author>
    <Description>Self-healing watchdog for the info-aggregator stack.</Description>
  </RegistrationInfo>
  <Triggers>
{trigger_xml}
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{escape(sid)}</UserId>
      <!-- S4U = run whether user is logged on or not, no password stored.
           Runs in session 0: no console window flash every 5 minutes. -->
      <LogonType>S4U</LogonType>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>{EXECUTION_TIME_LIMIT}</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>"{escape(str(PYTHON))}"</Command>
      <Arguments>"{escape(str(WATCHDOG))}" --once</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def _time_trigger() -> str:
    start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return f"""    <TimeTrigger>
      <StartBoundary>{start.strftime('%Y-%m-%dT%H:%M:%S')}</StartBoundary>
      <Enabled>true</Enabled>
      <Repetition>
        <Interval>{INTERVAL}</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
    </TimeTrigger>"""


def _boot_trigger() -> str:
    """系统启动时触发一次。

    为什么必须有它: 机器重启/关机后再开机, ``LogonTrigger`` 只在**用户
    登录**时触发 —— 开机后没人登录（或者用 S4U 上下文没匹配上）就没人
    拉回整套栈。实测 2026-11-04: 机器 18:45 挂掉、21:29 重启, 开机后
    看门狗**一次都没跑**, 整个栈空转了 1.7 小时, 采集完全停摆, 而
    周期任务那条的 "错过补跑" 也没生效（Last Run 停在 18:45）。

    BootTrigger 不依赖用户是否登录 —— 开机就跑一次看门狗, 把 backend /
    celery / frontend 拉回来, 之后才由周期触发器每 5 分钟巡检。
    """
    return """    <BootTrigger>
      <Enabled>true</Enabled>
      <Delay>PT1M</Delay>
    </BootTrigger>"""


def _logon_trigger(sid: str) -> str:
    return f"""    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{escape(sid)}</UserId>
    </LogonTrigger>"""


def _create(name: str, xml: str) -> bool:
    """Register a task from an XML definition."""
    with tempfile.NamedTemporaryFile(
        "w", suffix=".xml", delete=False, encoding="utf-16"
    ) as handle:
        handle.write(xml)
        path = handle.name
    try:
        result = subprocess.run(
            ["schtasks", "/Create", "/F", "/TN", name, "/XML", path],
            capture_output=True, timeout=60,
        )
    finally:
        Path(path).unlink(missing_ok=True)
    out = (result.stdout or b"").decode("utf-8", errors="replace").strip()
    err = (result.stderr or b"").decode("utf-8", errors="replace").strip()
    print(f"[{name}] rc={result.returncode}: {out or err}")
    return result.returncode == 0


def main() -> int:
    sid = current_user_sid()
    print(f"Registering watchdog tasks for SID {sid}")

    ok = True
    # 周期任务带 **两个**触发器：开机时（BootTrigger）+ 每 5 分钟。
    # 开机触发不依赖用户登录 —— 机器重启后没人拉回整套栈是最常见的中断。
    ok &= _create(TASK_WATCHDOG, _task_xml(_boot_trigger() + "\n" + _time_trigger(), sid))
    ok &= _create(TASK_LOGON, _task_xml(_logon_trigger(sid), sid))

    if not ok:
        print(
            "\nAt least one task failed to register. If this is an access-denied\n"
            "error, run this script from an elevated shell, or fall back to the\n"
            "HKCU Run key for the logon trigger (the MINUTE task needs no admin)."
        )
        return 1

    print("\nRegistered tasks:")
    for name in (TASK_WATCHDOG, TASK_LOGON):
        subprocess.run(["schtasks", "/Query", "/TN", name])
    return 0


if __name__ == "__main__":
    sys.exit(main())
