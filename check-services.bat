@echo off
REM ============================================================
REM  Info Aggregator - service status check
REM
REM  ASCII-only + CRLF on purpose (see start-all.bat).
REM ============================================================

setlocal
set "ROOT=%~dp0"
set "PY=%ROOT%backend\venv\Scripts\python.exe"

echo ============================================================
echo   Info Aggregator - service status
echo ============================================================
echo.

call :check_port 8000 "Backend API    http://localhost:8000"
call :check_port 3000 "Frontend       http://localhost:3000"
call :check_port 5433 "PostgreSQL     localhost:5433"
call :check_port 6379 "Redis          127.0.0.1:6379"

echo.
if exist "%PY%" (
    "%PY%" "%ROOT%scripts\start_redis.py" --check 2>&1 | findstr /C:"PONG" >nul
    if errorlevel 1 (
        echo [FAIL] Redis did not answer PING
    ) else (
        echo [OK]   Redis answered PING
    )
) else (
    echo [WARN] Python venv missing, skipped the Redis PING check
)

echo.
echo Logs: %ROOT%logs
echo ============================================================
goto :eof

:check_port
REM /C + trailing space: ":3000" would also match a listener on :30001
netstat -ano | findstr /C:":%~1 " | findstr "LISTENING" >nul
if %errorlevel%==0 (
    echo [OK]   %~2
) else (
    echo [FAIL] %~2
)
goto :eof
