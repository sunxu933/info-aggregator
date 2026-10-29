@echo off
REM ============================================================
REM  Start (or verify) Redis.
REM
REM  Redis is the Memurai service on 127.0.0.1:6379 (Windows
REM  native, installed under D:\Memurai). It used to run inside
REM  WSL Ubuntu, which made it the weakest link of the stack.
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
