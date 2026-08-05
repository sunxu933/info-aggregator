#!/bin/bash
# WSL Backend API 守护脚本 (使用 WSL 系统 Python - Linux 原生)
# Linux Python 可以直接连接 Docker Redis (172.17.0.2:6379) 和 PostgreSQL (127.0.0.1:5433)
# 保持运行以维持 WSL 会话活跃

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

echo "=== WSL Backend API 启动 (Linux Python) ==="
echo "开始时间: $(date '+%Y-%m-%d %H:%M:%S')"
echo "whoami: $(whoami)"
echo "pwd: $(pwd)"
echo "python3: $(which python3)"
python3 -c "import slowapi; print('slowapi OK:', slowapi.__file__)" 2>&1
echo ""

# 启动 Backend API
python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8000 \
  > /tmp/backend-api.log 2>&1 &
BACKEND_PID=$!
echo "Backend API PID: $BACKEND_PID (日志: /tmp/backend-api.log)"

echo ""
echo "=== Backend API 已启动，保持运行中 ==="
echo "PID: $BACKEND_PID"
echo "访问: http://localhost:8000"

# 保持脚本运行以维持 WSL 会话活跃
while true; do
    sleep 30
done
