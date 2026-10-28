@echo off
REM ============================================================
REM  Info Aggregator - stop all services
REM
REM  ASCII-only + CRLF on purpose (see start-all.bat).
REM ============================================================

setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%backend\venv\Scripts\python.exe"

if not exist "%PY%" (
    echo [ERROR] Python venv not found at %PY%
    pause
    exit /b 1
)

"%PY%" "%ROOT%scripts\stop_all.py"
echo.
pause
