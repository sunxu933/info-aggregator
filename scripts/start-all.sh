#!/bin/bash
# ============================================================
# Info Aggregator 智能一键启动脚本 (WSL 内运行)
# 自动处理: WSL/Docker 检查, 动态 Redis IP, 依赖检查,
#           进程清理, 服务启动, 健康检查
# 用法: bash scripts/start-all.sh
# ============================================================

set -u
LOG_DIR="/tmp/infoagg"
mkdir -p "$LOG_DIR"

# 颜色输出
GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
ok()   { echo -e "  ${GREEN}✅ $1${NC}"; }
fail() { echo -e "  ${RED}❌ $1${NC}"; }
info() { echo -e "  ${CYAN}ℹ️  $1${NC}"; }
warn() { echo -e "  ${YELLOW}⚠️  $1${NC}"; }

PROJECT_DIR="/mnt/f/学习/opensearch/info-aggregator"
BACKEND_DIR="$PROJECT_DIR/backend"
ENV_FILE="$BACKEND_DIR/.env"

# 显式设置环境
export HOME=/home/sunxu933
export PATH=/home/sunxu933/.local/bin:/usr/local/bin:/usr/bin:/bin

echo "============================================"
echo "  Info Aggregator 一键启动 (智能版)"
echo "  时间: $(date '+%Y-%m-%d %H:%M:%S')"
echo "============================================"

# ---------- 1. 检查 Docker ----------
echo ""
echo "[1/7] 检查 Docker 环境..."
DOCKER_OK=0
if docker ps >/dev/null 2>&1; then
    DOCKER_OK=1
    ok "Docker 守护进程运行中"
else
    warn "Docker 未就绪，尝试启动..."
    # 尝试启动 docker 服务
    sudo service docker start >/dev/null 2>&1 || true
    sleep 5
    if docker ps >/dev/null 2>&1; then
        DOCKER_OK=1
        ok "Docker 已启动"
    else
        fail "Docker 启动失败 (可能需要手动处理)"
        warn "尝试重启 WSL 后重试: wsl --shutdown && wsl -d Ubuntu"
        exit 1
    fi
fi

# ---------- 2. 检查/启动 Redis + PostgreSQL 容器 ----------
echo ""
echo "[2/7] 检查核心容器..."
# 检查 info-redis
if docker ps --format '{{.Names}}' | grep -q '^info-redis$'; then
    ok "info-redis 容器运行中"
else
    info "启动 info-redis 容器..."
    if docker start info-redis >/dev/null 2>&1; then
        ok "info-redis 已启动"
    else
        info "info-redis 不存在，创建..."
        docker run -d --name info-redis -p 6380:6379 --restart unless-stopped \
          -v redis_data:/data redis:7-alpine >/dev/null 2>&1 && ok "info-redis 已创建" || fail "创建失败"
    fi
fi
# 检查 info-postgres
if docker ps --format '{{.Names}}' | grep -q '^info-postgres$'; then
    ok "info-postgres 容器运行中"
else
    info "启动 info-postgres 容器..."
    if docker start info-postgres >/dev/null 2>&1; then
        ok "info-postgres 已启动"
    else
        fail "info-postgres 未运行 (需要 docker compose 创建)"
    fi
fi

# ---------- 3. 动态获取 Redis IP 并更新 .env ----------
echo ""
echo "[3/7] 配置 Redis 连接..."
sleep 3  # 等待容器完全就绪
REDIS_IP=$(docker inspect -f "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}" info-redis 2>/dev/null | awk '{print $1}')
if [ -z "$REDIS_IP" ]; then
    fail "无法获取 info-redis 容器 IP"
    exit 1
fi
ok "info-redis IP: $REDIS_IP"

# 更新 .env 中的 Redis URL (动态替换 IP)
if grep -q "REDIS_URL=redis://" "$ENV_FILE"; then
    sed -i "s|REDIS_URL=redis://[0-9.]*:6379|REDIS_URL=redis://$REDIS_IP:6379|" "$ENV_FILE"
    sed -i "s|CELERY_BROKER_URL=redis://[0-9.]*:6379|CELERY_BROKER_URL=redis://$REDIS_IP:6379|" "$ENV_FILE"
    sed -i "s|CELERY_RESULT_BACKEND=redis://[0-9.]*:6379|CELERY_RESULT_BACKEND=redis://$REDIS_IP:6379|" "$ENV_FILE"
    ok ".env 已更新为 $REDIS_IP"
else
    warn ".env 中未找到 REDIS_URL 配置"
fi

# 验证 Redis 连通性
if python3 -c "
import redis
r = redis.Redis(host='$REDIS_IP', port=6379, db=0, socket_timeout=3)
r.ping()
" 2>/dev/null; then
    ok "Redis 连接正常"
else
    warn "Redis 尚未就绪，等待 5 秒重试..."
    sleep 5
    python3 -c "
import redis
r = redis.Redis(host='$REDIS_IP', port=6379, db=0, socket_timeout=3)
r.ping()
" 2>/dev/null && ok "Redis 连接正常" || fail "Redis 连接失败"
fi

# 验证 PostgreSQL
if python3 -c "
import asyncio, asyncpg
async def t():
    conn = await asyncpg.connect('postgresql://postgres:postgres@127.0.0.1:5433/info_aggregator', timeout=3)
    await conn.close()
asyncio.run(t())
" 2>/dev/null; then
    ok "PostgreSQL 连接正常"
else
    warn "PostgreSQL 连接失败，等待 5 秒重试..."
    sleep 5
    python3 -c "
import asyncio, asyncpg
async def t():
    conn = await asyncpg.connect('postgresql://postgres:postgres@127.0.0.1:5433/info_aggregator', timeout=3)
    await conn.close()
asyncio.run(t())
" 2>/dev/null && ok "PostgreSQL 连接正常" || warn "PostgreSQL 连接异常"
fi

# ---------- 4. 检查 Python 依赖 ----------
echo ""
echo "[4/7] 检查 Python 依赖..."
cd "$BACKEND_DIR"
MISSING=()
python3 -c "import sqlalchemy, asyncpg, slowapi, nest_asyncio, redis, feedparser, trafilatura, sklearn, pydantic" 2>/dev/null || {
    MISSING=("sqlalchemy asyncpg slowapi nest_asyncio redis feedparser trafilatura scikit-learn")
}
if [ ${#MISSING[@]} -gt 0 ]; then
    warn "缺失依赖: $MISSING，自动安装 (清华镜像)..."
    pip3 install --break-system-packages -i https://pypi.tuna.tsinghua.edu.cn/simple \
      sqlalchemy asyncpg slowapi nest_asyncio redis feedparser trafilatura scikit-learn \
      python-jose passlib bcrypt psycopg-binary python-dotenv alembic pgvector \
      httpx beautifulsoup4 tencentcloud-sdk-python-wsa tencentcloud-sdk-python-common 'pydantic[email]' \
      >/dev/null 2>&1 && ok "依赖安装完成" || fail "依赖安装失败"
else
    ok "依赖完整"
fi

# ---------- 5. 清理残留进程 ----------
echo ""
echo "[5/7] 清理残留进程..."
kill -9 $(pgrep -f "python3 -m uvicorn" 2>/dev/null) 2>/dev/null
kill -9 $(pgrep -f "python3 -m celery" 2>/dev/null) 2>/dev/null
sleep 1
ok "残留进程已清理"

# ---------- 6. 启动服务 (setsid 持久化) ----------
echo ""
echo "[6/7] 启动服务..."

# 环境变量
export CELERY_BROKER_URL="redis://$REDIS_IP:6379/1"
export CELERY_RESULT_BACKEND="redis://$REDIS_IP:6379/2"
export REDIS_URL="redis://$REDIS_IP:6379/0"
export DATABASE_URL="postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/info_aggregator"
export CELERY_ALWAYS_EAGER=false
export CELERY_EAGER_PROPAGATES=false
export CELERY_BEAT_SCHEDULE_ENABLED=true
export APP_ENV=development
export DEBUG=true
export SECRET_KEY=info-aggregator-dev-secret-key-change-in-production
export API_KEY=change-this-api-key-in-production
export LOG_LEVEL=INFO
export LOG_FORMAT=text
export EMBEDDING_PROVIDER=minimax
export EMBEDDING_API_KEY=sk-cp-OCF2wv46So4X2QeRJaDr7R9W277hcXQsPFXTYssd9vSflQJx7NxYdbGGzcW6YSlx7a1nzNzjD4oMkW_InK0rzVKQDa4-xvruwRrJsFKi87finLlJ4QKG1Ls
export SCORING_PROVIDER=deepseek
export SCORING_API_KEY=sk-906102c72c1d4677904d83549ce3f85e
export HTTP_PROXY=
export HTTPS_PROXY=
export PYTHONPATH="$BACKEND_DIR"

# 启动 Celery Worker
info "启动 Celery Worker..."
setsid nohup python3 -m celery -A app.tasks.celery_app:celery_app worker \
  --pool=solo --loglevel=info --queues=celery,fetch,discovery,scoring -n worker1 \
  > /tmp/celery-worker.log 2>&1 < /dev/null &
sleep 4

# 启动 Celery Beat
info "启动 Celery Beat..."
setsid nohup python3 -m celery -A app.tasks.celery_app:celery_app beat \
  --loglevel=info --schedule=/tmp/celerybeat-schedule \
  > /tmp/celery-beat.log 2>&1 < /dev/null &
sleep 4

# 启动 Backend API
info "启动 Backend API..."
setsid nohup python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 \
  > /tmp/backend-api.log 2>&1 < /dev/null &

# ---------- 7. 健康检查 ----------
echo ""
echo "[7/7] 健康检查 (等待服务就绪)..."
BACKEND_READY=0
for i in $(seq 1 12); do
    sleep 5
    if curl -s http://localhost:8000/health >/dev/null 2>&1; then
        BACKEND_READY=1
        break
    fi
    [ $((i % 3)) -eq 0 ] && info "等待 Backend 就绪... ($((i*5))s)"
done

echo ""
echo "============================================"
echo "  服务状态报告"
echo "============================================"
# Backend
if [ "$BACKEND_READY" -eq 1 ]; then
    HEALTH=$(curl -s http://localhost:8000/health 2>/dev/null)
    ok "Backend API (8000): $HEALTH"
else
    fail "Backend API (8000): 未就绪 - 查看 /tmp/backend-api.log"
fi
# Celery
if pgrep -f "celery.*worker1" >/dev/null 2>&1; then ok "Celery Worker: 运行中"; else fail "Celery Worker: 未运行"; fi
if pgrep -f "celery.*beat" >/dev/null 2>&1; then ok "Celery Beat: 运行中"; else fail "Celery Beat: 未运行"; fi
# Redis
if python3 -c "import redis; redis.Redis(host='$REDIS_IP',port=6379,db=0,socket_timeout=3).ping()" 2>/dev/null; then
    ok "Redis ($REDIS_IP:6379): 正常"
else
    fail "Redis: 异常"
fi
# PostgreSQL
if python3 -c "import asyncio,asyncpg; asyncio.run(asyncpg.connect('postgresql://postgres:postgres@127.0.0.1:5433/info_aggregator',timeout=3))" 2>/dev/null; then
    ok "PostgreSQL (5433): 正常"
else
    fail "PostgreSQL: 异常"
fi

echo ""
echo "日志文件: /tmp/backend-api.log, /tmp/celery-worker.log, /tmp/celery-beat.log"
echo "停止服务: bash scripts/stop-all.sh"
echo "============================================"
