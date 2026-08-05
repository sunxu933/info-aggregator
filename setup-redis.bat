@echo off
chcp 65001 >nul
echo Setting up Redis port forwarding for WSL2 Docker...

:: Kill any existing processes on port 6380
for /f "tokens=5" %%a in ('netstat -ano ^| findstr :6380 ^| findstr LISTENING') do (
    echo Killing process %%a on port 6380...
    taskkill /F /PID %%a 2>nul
)

:: Wait a moment
timeout /t 2 >nul

:: The WSL socat should be running in WSL to forward 6380 -> Docker Redis
echo Starting socat in WSL...
wsl -d Ubuntu -e bash -c "pkill -f 'socat.*6380' 2>/dev/null; socat TCP-LISTEN:6380,bind=127.0.0.1,fork,reuseaddr TCP:172.17.0.2:6379 &"

timeout /t 2 >nul

:: Test the connection
echo Testing Redis connection...
cd /d "%~dp0backend"
call venv\Scripts\python.exe -c "import redis; r = redis.Redis(host='127.0.0.1', port=6380, db=0, socket_timeout=5); print(f'Redis ping: {r.ping()}')"

if %errorlevel% equ 0 (
    echo.
    echo Redis connection successful!
) else (
    echo.
    echo Redis connection failed! Please check WSL Docker status.
)

pause
