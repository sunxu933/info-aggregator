@echo off
REM ============================================================
REM  Info Aggregator - start all services (no console windows)
REM
REM  This file is intentionally ASCII-only and CRLF-terminated:
REM  cmd.exe mis-decodes non-ASCII batch files on a Chinese
REM  Windows console (codepage 936), which used to corrupt the
REM  WSL path and silently break the WSL startup step.
REM
REM  Every path is resolved from %~dp0 at runtime, so the
REM  project can live in any folder.
REM ============================================================

setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%backend\venv\Scripts\python.exe"

if not exist "%PY%" (
    echo [ERROR] Python venv not found at:
    echo         %PY%
    echo         Run: python -m venv backend\venv
    echo         Then: backend\venv\Scripts\pip install -r backend\requirements\requirements.txt
    pause
    exit /b 1
)

echo ============================================================
echo   Info Aggregator - starting all services
echo ============================================================
echo.

echo [1/3] Redis (Memurai service) ...
"%PY%" "%ROOT%scripts\start_redis.py"
if errorlevel 1 (
    echo   [WARN] Redis is not available. Queue and cache features will fail.
    echo.
)

echo [2/3] Backend + Celery worker/beat + Frontend ...
"%PY%" "%ROOT%scripts\start_all.py"
if errorlevel 1 (
    echo   [ERROR] start_all.py failed.
    pause
    exit /b 1
)

echo.
echo ============================================================
echo   Services are starting in the background.
echo   Frontend : http://localhost:3000
echo   API      : http://localhost:8000
echo   Swagger  : http://localhost:8000/docs
echo   Health   : http://localhost:8000/health
echo.
echo   Logs     : %ROOT%logs
echo   Stop     : stop-all.bat
echo ============================================================
echo.
pause
