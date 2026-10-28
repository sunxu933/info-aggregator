#!/bin/bash
# 在 WSL 中使用 Windows Python 启动 Celery Worker + Beat
# 直接后台运行（&），日志写入 /tmp
# 直接连接 Docker Redis (127.0.0.1:6379)

cd /mnt/f/学习/opensearch/info-aggregator/backend

# 设置环境变量
export CELERY_BROKER_URL=redis://127.0.0.1:6379/1
export CELERY_RESULT_BACKEND=redis://127.0.0.1:6379/2
export REDIS_URL=redis://127.0.0.1:6379/0
export DATABASE_URL=postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/info_aggregator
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

# 设置 PYTHONPATH 为 Windows 格式的路径
export PYTHONPATH="F:\学习\opensearch\info-aggregator\backend"

echo "=== WSL Celery 服务启动 ==="
echo "Broker: $CELERY_BROKER_URL"
echo ""

# 启动 Celery Worker (后台运行)
echo "[1] 启动 Celery Worker..."
./venv/Scripts/python.exe -m celery -A app.tasks.celery_app:celery_app worker \
  --pool=solo \
  --loglevel=info \
  --queues=celery,fetch,discovery,scoring \
  -n worker1 \
  > /tmp/celery-worker.log 2>&1 &
echo "  Worker 已启动 (日志: /tmp/celery-worker.log)"

sleep 5

# 启动 Celery Beat
echo "[2] 启动 Celery Beat..."
./venv/Scripts/python.exe -m celery -A app.tasks.celery_app:celery_app beat \
  --loglevel=info \
  --schedule=/tmp/celerybeat-schedule \
  > /tmp/celery-beat.log 2>&1 &
echo "  Beat 已启动 (日志: /tmp/celery-beat.log)"

sleep 5

echo ""
echo "=== 启动完成 ==="
echo "查看日志: tail -f /tmp/celery-worker.log"
echo "停止服务: pkill -f 'celery.*info_aggregator'"
