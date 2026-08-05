#!/bin/bash
# ============================================================
# Info Aggregator 停止脚本 (WSL 内运行)
# 用法: bash scripts/stop-all.sh
# ============================================================

set -u
GREEN='\033[0;32m'; RED='\033[0;31m'; NC='\033[0m'
ok()   { echo -e "  ${GREEN}✅ $1${NC}"; }
fail() { echo -e "  ${RED}❌ $1${NC}"; }

echo "============================================"
echo "  Info Aggregator 服务停止"
echo "  时间: $(date '+%Y-%m-%d %H:%M:%S')"
echo "============================================"

echo ""
echo "[1/3] 停止 Backend API..."
if pgrep -f "python3 -m uvicorn" >/dev/null 2>&1; then
    kill -9 $(pgrep -f "python3 -m uvicorn") 2>/dev/null
    ok "Backend API 已停止"
else
    info="Backend API 未运行"
    echo "  $info"
fi

echo "[2/3] 停止 Celery Worker + Beat..."
if pgrep -f "python3 -m celery" >/dev/null 2>&1; then
    kill -9 $(pgrep -f "python3 -m celery") 2>/dev/null
    ok "Celery 已停止"
else
    echo "  Celery 未运行"
fi

echo "[3/3] 确认清理..."
sleep 1
REMAIN=$(pgrep -fc "python3 -m (uvicorn|celery)" 2>/dev/null | tr -d '[:space:]' || echo 0)
if [ "$REMAIN" = "0" ]; then
    ok "所有 WSL 服务已停止"
else
    fail "仍有 $REMAIN 个进程残留"
fi

echo ""
echo "提示: 前端 (npm) 如需停止, 在 Windows 上关闭对应窗口或:"
echo "  taskkill /F /IM node.exe"
echo "============================================"
