@echo off
chcp 936 >nul
title Info Aggregator 一键启动
echo ==========================================
echo   Info Aggregator 一键启动
echo ==========================================
echo.

:: ============================================
:: 1. 确保 WSL 已启动
:: ============================================
echo [1/4] 检查 WSL...
wsl -d Ubuntu -e echo "WSL OK" >nul 2>&1
if %errorlevel%==0 (
    echo       WSL 运行正常
) else (
    echo       WSL 未启动，正在启动...
    wsl -d Ubuntu -e echo "WSL started"
    timeout /t 5 /nobreak >nul
)
echo.

:: ============================================
:: 2. 启动 WSL 后端服务 (Backend + Celery)
:: ============================================
echo [2/4] 启动 WSL 后端服务 (Backend + Celery)...
wsl -d Ubuntu -e bash /mnt/f/学习/opensearch/info-aggregator/scripts/start-all.sh
echo.

:: ============================================
:: 3. 启动 Frontend
:: ============================================
echo [3/4] 检查前端服务...
netstat -ano | findstr ":3000" | findstr "LISTENING" >nul
if %errorlevel%==0 (
    echo       前端已在运行 (端口 3000)
) else (
    echo       启动前端 (Next.js)...
    start "InfoAgg-Frontend" cmd /k "cd /d %~dp0frontend && npm run dev"
)
echo.

:: ============================================
:: 4. 完成
:: ============================================
echo [4/4] 启动完成!
echo.
echo   ==========================================
echo   访问地址:
echo     前端:   http://localhost:3000
echo     API:    http://localhost:8000
echo     Swagger: http://localhost:8000/docs
echo   ==========================================
echo.
echo 提示: 停止服务请运行 stop-all.bat
echo.
pause
