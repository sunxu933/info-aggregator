# 故障排查

本文档提供常见问题的排查步骤和解决方案。

## 快速诊断

### 健康检查

首先检查服务健康状态:

```bash
curl http://localhost:8000/health
```

预期响应:
```json
{
  "status": "healthy",
  "database": "connected",
  "redis": "connected",
  "timestamp": "2024-01-15T10:30:00Z"
}
```

### 检查服务状态

```bash
docker-compose ps
```

确保所有服务状态为 `Up` 或 `Up (healthy)`。

### 查看日志

```bash
# 查看所有服务日志
docker-compose logs

# 查看特定服务日志
docker-compose logs backend
docker-compose logs postgres
docker-compose logs celery_worker

# 跟踪实时日志
docker-compose logs -f backend
```

## 数据库问题

### 连接失败

**错误信息:**
```
could not connect to server: Connection refused
psql: error: connection to server at "localhost:5432" failed
```

**排查步骤:**

1. 检查 PostgreSQL 容器状态:
```bash
docker-compose ps postgres
```

2. 查看容器日志:
```bash
docker-compose logs postgres
```

3. 等待健康检查完成 (初次启动可能需要 30-60 秒):
```bash
# 查看健康检查状态
docker inspect --format='{{.State.Health.Status}}' postgres-1
```

4. 检查数据库连接字符串:
```bash
# 确认 .env 配置
cat .env | grep DATABASE
```

**解决方案:**

1. 重启 PostgreSQL 容器:
```bash
docker-compose restart postgres
```

2. 如果容器损坏，重建:
```bash
docker-compose down
docker volume rm info-aggregator_postgres_data
docker-compose up -d postgres
```

### 迁移失败

**错误信息:**
```
alembic.util.exc.CommandError: Target database is not up to date
```

**排查步骤:**

1. 查看当前迁移版本:
```bash
docker-compose exec backend alembic current
```

2. 查看迁移历史:
```bash
docker-compose exec backend alembic history
```

**解决方案:**

1. 升级到最新版本:
```bash
docker-compose exec backend alembic upgrade head
```

2. 如果迁移冲突，回滚后重试:
```bash
docker-compose exec backend alembic downgrade base
docker-compose exec backend alembic upgrade head
```

### 权限错误

**错误信息:**
```
permission denied for database aggregator
```

**解决方案:**

1. 进入容器:
```bash
docker-compose exec postgres psql -U postgres
```

2. 授予权限:
```sql
GRANT ALL PRIVILEGES ON DATABASE aggregator TO postgres;
\c aggregator
GRANT ALL ON SCHEMA public TO postgres;
```

## Redis 问题

### 连接失败

**错误信息:**
```
Error 111 connecting to redis:6379. Connection refused
```

**排查步骤:**

1. 检查 Redis 容器:
```bash
docker-compose ps redis
```

2. 测试连接:
```bash
docker-compose exec redis redis-cli ping
# 预期输出: PONG
```

**解决方案:**

1. 重启 Redis:
```bash
docker-compose restart redis
```

### 内存不足

**错误信息:**
```
OOM command not allowed when used memory > 'maxmemory'
```

**解决方案:**

1. 编辑 `docker-compose.yml`，增加 Redis 内存限制:
```yaml
redis:
  command: redis-server --maxmemory 512mb --maxmemory-policy allkeys-lru
```

2. 重启服务:
```bash
docker-compose up -d redis
```

## 后端问题

### 启动失败

**错误信息:**
```
uvicorn.error: App startup error
```

**排查步骤:**

1. 检查端口占用:
```bash
netstat -ano | findstr :8000  # Windows
lsof -i :8000                 # Linux/Mac
```

2. 查看详细日志:
```bash
docker-compose logs backend
```

3. 验证环境变量:
```bash
docker-compose exec backend env | grep -E "(DATABASE|REDIS|EMBEDDING|SCORING)"
```

**解决方案:**

1. 修改端口:
```bash
# 编辑 .env
API_PORT=8001
```

2. 确保依赖已安装:
```bash
docker-compose build --no-cache backend
docker-compose up -d backend
```

### API 密钥错误

**错误信息:**
```
Invalid API key or quota exceeded
```

**排查步骤:**

1. 验证密钥配置:
```bash
docker-compose exec backend python -c "
from app.config import settings
print('Embedding API Key:', settings.embedding_api_key[:10] + '...')
print('Scoring API Key:', settings.scoring_api_key[:10] + '...')
"
```

2. 检查 API 密钥是否正确:
```bash
# Jina AI
curl https://api.jina.ai/v1/embeddings \
  -H "Authorization: Bearer YOUR_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"input":"test","model":"jina-embeddings-v2-base-zh"}'
```

**解决方案:**

1. 更新 `.env` 文件中的 API 密钥
2. 重启服务:
```bash
docker-compose restart backend
```

### CORS 错误

**错误信息 (浏览器控制台):**
```
Access to XMLHttpRequest at 'http://localhost:8000/api/v1/domains/'
from origin 'http://localhost:3000' has been blocked by CORS policy
```

**解决方案:**

1. 编辑 `.env`:
```env
CORS_ORIGINS=["http://localhost:3000", "http://localhost:8000"]
```

2. 重启服务:
```bash
docker-compose restart backend
```

## Celery 问题

### 任务不执行

**排查步骤:**

1. 检查 Worker 状态:
```bash
docker-compose ps celery_worker
```

2. 查看 Worker 日志:
```bash
docker-compose logs celery_worker
```

3. 检查队列:
```bash
docker-compose exec redis redis-cli LLEN celery
```

**解决方案:**

1. 重启 Worker:
```bash
docker-compose restart celery_worker
```

2. 确保依赖已安装:
```bash
docker-compose exec backend celery -A app.tasks.celery_app inspect active
```

### Beat 任务不触发

**排查步骤:**

1. 检查 Beat 日志:
```bash
docker-compose logs celery_beat
```

2. 查看注册的任务:
```bash
docker-compose exec backend celery -A app.tasks.celery_app inspect registered
```

**解决方案:**

1. 重启 Beat:
```bash
docker-compose restart celery_beat
```

2. 检查定时任务配置:
```bash
docker-compose exec backend python -c "
from app.tasks.scheduled import beat_schedule
print(beat_schedule)
"
```

## 前端问题

### 无法连接后端

**错误信息:**
```
Network Error / Connection refused
```

**排查步骤:**

1. 检查后端是否运行:
```bash
curl http://localhost:8000/health
```

2. 检查前端配置:
```bash
cat frontend/.env.local | grep API
```

**解决方案:**

1. 编辑 `frontend/.env.local`:
```env
NEXT_PUBLIC_API_URL=http://localhost:8000
```

2. 重启前端:
```bash
docker-compose restart frontend
```

### 构建失败

**错误信息:**
```
Module not found: Can't resolve '@module'
```

**解决方案:**

1. 清理并重建:
```bash
docker-compose down
docker-compose build --no-cache frontend
docker-compose up -d frontend
```

2. 检查依赖:
```bash
docker-compose exec frontend npm install
```

## 性能问题

### 响应缓慢

**排查步骤:**

1. 检查资源使用:
```bash
docker stats
```

2. 查看数据库查询:
```bash
docker-compose logs postgres | grep "duration"
```

**解决方案:**

1. 增加数据库连接池
2. 启用 Redis 缓存
3. 优化数据库索引

### 内存不足

**错误信息:**
```
java.lang.OutOfMemoryError
```

**解决方案:**

1. 限制 Docker 内存:
```yaml
# docker-compose.yml
services:
  backend:
    deploy:
      resources:
        limits:
          memory: 2G
```

2. 清理未使用的镜像:
```bash
docker system prune -a
```

## 日志调试

### 启用调试模式

编辑 `.env`:
```env
LOG_LEVEL=DEBUG
```

### 启用 SQL 日志

```bash
docker-compose exec backend python -c "
from app.database import engine
import logging
logging.basicConfig()
logging.getLogger('sqlalchemy.engine').setLevel(logging.DEBUG)
"
```

## 数据恢复

### 从备份恢复

```bash
# 停止服务
docker-compose down

# 创建新数据库
docker-compose up -d postgres
docker-compose exec postgres psql -U postgres -c "DROP DATABASE IF EXISTS aggregator;"
docker-compose exec postgres psql -U postgres -c "CREATE DATABASE aggregator;"

# 恢复数据
docker-compose exec -T postgres psql -U postgres aggregator < backup.sql

# 重启服务
docker-compose up -d
```

## 获取帮助

### 查看文档

- [部署指南](./deployment.md)
- [配置说明](./configuration.md)
- [API文档](./api.md)

### 检查 Issues

访问项目 GitHub Issues 页面搜索类似问题。

### 收集诊断信息

```bash
# 创建诊断报告
docker-compose ps > diagnostic.txt
docker-compose logs --tail=100 >> diagnostic.txt
docker stats --no-stream >> diagnostic.txt
```

### 联系支持

提供以下信息:
- 诊断报告
- 错误截图
- 复现步骤
- 环境信息 (OS, Docker 版本)

## 常用命令速查

```bash
# 服务管理
docker-compose up -d                    # 启动所有服务
docker-compose down                     # 停止所有服务
docker-compose restart [service]        # 重启服务
docker-compose logs -f [service]        # 查看日志

# 数据库
docker-compose exec postgres psql -U postgres aggregator  # 进入数据库
docker-compose exec backend alembic upgrade head           # 运行迁移

# 缓存清理
docker-compose exec redis redis-cli FLUSHALL               # 清空 Redis

# 完全重建
docker-compose down -v                                    # 删除卷
docker-compose up -d --build                              # 重建并启动
```
