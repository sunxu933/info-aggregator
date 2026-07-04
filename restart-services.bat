@echo off
chcp 65001 >nul
setlocal

set ROOT=F:\学习\opensearch\info-aggregator
set PYEXE=C:\Program Files\Python311\python.exe
set LOGDIR=%ROOT%\logs

if not exist "%LOGDIR%" mkdir "%LOGDIR%"

echo === 杀掉旧进程 ===
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8000.*LISTENING"') do (
  echo   kill backend pid=%%p
  taskkill /F /PID %%p 2>nul
)
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":3000.*LISTENING"') do (
  echo   kill frontend pid=%%p
  taskkill /F /PID %%p 2>nul
)
timeout /t 2 /nobreak >nul

echo === 启动后端 (port 8000) ===
start "InfoAgg-Backend" /MIN cmd /c "cd /d %ROOT%\backend && "%PYEXE%" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --log-level warning > "%LOGDIR%\backend-now.log" 2>&1"

echo === 启动前端 (port 3000) ===
start "InfoAgg-Frontend" /MIN cmd /c "cd /d %ROOT%\frontend && npx next dev -p 3000 > "%LOGDIR%\frontend-now.log" 2>&1"

echo === 等待服务就绪 ===
set /a count=0
:waitloop
set /a count+=1
curl -s -o nul -w "  backend=%{http_code}" http://localhost:8000/api/v1/domains/ 2>nul
curl -s -o nul -w "  frontend=%{http_code}" http://localhost:3000/ 2>nul
echo.
if %count% GEQ 8 goto done
timeout /t 3 /nobreak >nul
goto waitloop

:done
echo.
echo === 完成 ===
endlocal
