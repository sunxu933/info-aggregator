#!/bin/bash
# WSL Celery 服务启动脚本 (使用 WSL 系统 Python - Linux 原生)
# Linux Python 可以直接连接 Docker Redis (172.17.0.2:6379)
# 使用 wait 保持脚本运行，维持 WSL 会话活跃

# 项目目录 (Linux 路径)
PROJECT_DIR="/mnt/f/学习/opensearch/info-aggregator/backend"
cd "$PROJECT_DIR"

# 显式设置环境（计划任务环境下可能缺少）
export HOME=/home/sunxu933
export PATH=/home/sunxu933/.local/bin:/usr/local/bin:/usr/bin:/bin

# 设置环境变量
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

# PYTHONPATH 使用 Linux 路径
export PYTHONPATH="$PROJECT_DIR"

echo "=== WSL Celery 服务启动 (Linux Python) ==="
echo "Broker: $CELERY_BROKER_URL"
echo "开始时间: $(date '+%Y-%m-%d %H:%M:%S')"
echo ""

# 清理旧进程
kill -9 $(pgrep -f "celery.*info_aggregator" 2>/dev/null) 2>/dev/null
sleep 1

# 启动 Celery Worker
echo "[1] 启动 Celery Worker..."
python3 -m celery -A app.tasks.celery_app:celery_app worker \
  --pool=solo \
  --loglevel=info \
  --queues=celery,fetch,discovery,scoring \
  -n worker1 \
  > /tmp/celery-worker.log 2>&1 &
WORKER_PID=$!
echo "  Worker PID: $WORKER_PID (日志: /tmp/celery-worker.log)"

sleep 3

# 启动 Celery Beat
echo "[2] 启动 Celery Beat..."
python3 -m celery -A app.tasks.celery_app:celery_app beat \
  --loglevel=info \
  --schedule=/tmp/celerybeat-schedule \
  > /tmp/celery-beat.log 2>&1 &
BEAT_PID=$!
echo "  Beat PID: $BEAT_PID (日志: /tmp/celery-beat.log)"

echo ""
echo "=== Celery 服务已启动，保持运行中 ==="
echo "Worker PID: $WORKER_PID | Beat PID: $BEAT_PID"
echo "按 Ctrl+C 停止"

# 保持脚本运行以维持 WSL 会话活跃
while true; do
    sleep 30
done
