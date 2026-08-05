#!/bin/bash
# 在 WSL 中测试 Redis 连接 (使用 Windows Python + Docker 容器 IP)
cd /mnt/f/学习/opensearch/info-aggregator/backend
DOCKER_IP=$(docker inspect -f "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}" info-redis 2>/dev/null)
echo "Docker IP: $DOCKER_IP"
./venv/Scripts/python.exe -c "
import redis
r = redis.Redis(host='$DOCKER_IP', port=6379, db=0, socket_timeout=5)
print('Redis PING:', r.ping())
print('DB size:', r.dbsize())
print('Server version:', r.info()['redis_version'])
" 2>&1