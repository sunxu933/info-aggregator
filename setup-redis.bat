@echo off
REM ============================================================
REM  Start (or verify) Redis.
REM
REM  Redis runs inside WSL Ubuntu on 127.0.0.1:6379. The old
REM  6380 socat/portproxy forwarding pointed at a Docker IP that
REM  no longer existed, so every Redis call hung until timeout.
REM ============================================================

setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%backend\venv\Scripts\python.exe"

if not exist "%PY%" (
    echo [ERROR] Python venv not found at %PY%
    pause
    exit /b 1
)

"%PY%" "%ROOT%scripts\start_redis.py" %*
echo.
pause
