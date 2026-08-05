@echo off
chcp 936 >nul
title Info Aggregator 一键停止
echo ==========================================
echo   Info Aggregator 服务停止
echo ==========================================
echo.

:: 停止 WSL 后端服务
echo [1/3] 停止 WSL 后端 (Backend + Celery)...
wsl -d Ubuntu -e bash /mnt/f/学习/opensearch/info-aggregator/scripts/stop-all.sh
echo.

:: 停止前端
echo [2/3] 停止前端...
taskkill /F /FI "WINDOWTITLE eq InfoAgg-Frontend*" >nul 2>&1
netstat -ano | findstr ":3000" | findstr "LISTENING" >nul
if %errorlevel%==0 (
    for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":3000" ^| findstr "LISTENING"') do (
        taskkill /F /PID %%a >nul 2>&1
    )
    echo       前端已停止
) else (
    echo       前端未运行
)
echo.

:: 确认
echo [3/3] 完成!
echo.
echo 提示: 如需同时停止 Docker 容器, 可运行:
echo   wsl -d Ubuntu -e docker stop info-redis info-postgres
echo.
pause
