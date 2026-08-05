#!/bin/bash
# 在 WSL 内部用 setsid 启动 Celery + Backend（脱离终端，真正持久化）
# 使用 WSL 系统 Python (Linux 原生) - 可直接连接 Docker Redis 172.17.0.2:6379

PROJECT_DIR="/mnt/f/学习/opensearch/info-aggregator/backend"
cd "$PROJECT_DIR"

export HOME=/home/sunxu933
export PATH=/home/sunxu933/.local/bin:/usr/local/bin:/usr/bin:/bin
export CELERY_BROKER_URL=redis://172.17.0.2:6379/1
export CELERY_RESULT_BACKEND=redis://172.17.0.2:6379/2
export REDIS_URL=redis://172.17.0.2:6379/0
export DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5433/info_aggregator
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
export DISCOVERY_INSECURE_SSL=false
export SCORING_DAILY_LIMIT=200
export SCORING_ALERT_THRESHOLD=0.8
export PYTHONPATH="$PROJECT_DIR"

echo "=== WSL 服务启动 (setsid) ==="
echo "开始时间: $(date '+%Y-%m-%d %H:%M:%S')"
echo ""

# 清理旧进程
kill -9 $(pgrep -f "python3 -m uvicorn" 2>/dev/null) 2>/dev/null
kill -9 $(pgrep -f "python3 -m celery" 2>/dev/null) 2>/dev/null
sleep 1

# 启动 Celery Worker
echo "[1] 启动 Celery Worker..."
setsid nohup python3 -m celery -A app.tasks.celery_app:celery_app worker \
  --pool=solo --loglevel=info --queues=celery,fetch,discovery,scoring -n worker1 \
  > /tmp/celery-worker.log 2>&1 < /dev/null &
sleep 5

# 启动 Celery Beat
echo "[2] 启动 Celery Beat..."
setsid nohup python3 -m celery -A app.tasks.celery_app:celery_app beat \
  --loglevel=info --schedule=/tmp/celerybeat-schedule \
  > /tmp/celery-beat.log 2>&1 < /dev/null &
sleep 5

# 启动 Backend API
echo "[3] 启动 Backend API..."
setsid nohup python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 \
  > /tmp/backend-api.log 2>&1 < /dev/null &
sleep 10

echo ""
echo "=== 进程验证 ==="
ps aux | grep -E "celery.*worker1|celery.*beat|uvicorn" | grep -v grep | head -5
echo ""
echo "=== 服务检查 ==="
echo "Backend: $(curl -s http://localhost:8000/health 2>/dev/null || echo '未就绪')"
echo ""
echo "日志: /tmp/backend-api.log, /tmp/celery-worker.log, /tmp/celery-beat.log"
