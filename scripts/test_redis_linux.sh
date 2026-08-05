#!/bin/bash
# WSL Linux Python 测试 Docker Redis 连接
python3 -c "
import redis
r = redis.Redis(host='172.17.0.2', port=6379, db=0, socket_timeout=5)
print('Redis PING:', r.ping())
print('DB size:', r.dbsize())
print('版本:', r.info()['redis_version'])
" 2>&1
