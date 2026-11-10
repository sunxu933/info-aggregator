#!/usr/bin/env bash
# 容器入口: 立即启动 supervisord (uvicorn 秒级监听端口满足平台健康检查;
# 数据库等待与迁移由独立 program:migrate 并行执行)
set -euo pipefail

export PORT="${PORT:-9000}"
exec "$@"
