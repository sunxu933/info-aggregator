# 部署指南

## 前置要求

- Docker 20.10+
- Docker Compose 2.0+
- 8GB+ 内存
- 20GB+ 磁盘空间

## 快速部署

### 1. 克隆项目

```bash
git clone <repo-url>
cd info-aggregator
```

### 2. 配置环境变量

```bash
cp .env.example .env
# 编辑.env文件，填入API密钥
```

必需的环境变量 (完整列表见 `backend/.env.example`):

| 变量名 | 说明 | 默认值 |
|--------|------|--------|
| `DATABASE_URL` | PostgreSQL 连接串 (含 pgvector) | - |
| `REDIS_URL` | Redis 连接 | redis://localhost:6379/0 |
| `CELERY_BROKER_URL` | Celery broker | redis://localhost:6379/1 |
| `EMBEDDING_PROVIDER` | 嵌入模型提供商 (jina/zhipu/openai) | openai |
| `EMBEDDING_API_KEY` | 嵌入模型 API 密钥 | - |
| `JINA_API_KEY` | Jina 嵌入密钥 (使用 jina 时) | - |
| `SECRET_KEY` | JWT 签名密钥 (生产必须修改) | - |
| `SCORING_DAILY_LIMIT` | LLM 评分每日调用上限 | 200 |

### 3. 启动服务

```bash
# 启动所有服务
docker-compose up -d

# 查看服务状态
docker-compose ps

# 查看日志
docker-compose logs -f
```

服务包括:
- `postgres` - PostgreSQL 数据库
- `redis` - Redis 缓存和消息队列
- `backend` - FastAPI 后端服务
- `celery_worker` - 异步任务处理器
- `celery_beat` - 定时任务调度器
- `frontend` - Next.js 前端服务

### 4. 初始化数据库

```bash
# 运行数据库迁移
docker-compose exec backend alembic upgrade head
```

### 5. 初始化PropTech领域

```bash
# 创建默认领域和示例信源
docker-compose exec backend python scripts/init_proptech.py
```

## 服务访问

| 服务 | 地址 | 说明 |
|------|------|------|
| 前端 | http://localhost:3000 | Next.js Web界面 |
| API文档 | http://localhost:8000/docs | Swagger UI |
| 后端API | http://localhost:8000/api/v1 | REST API |
| 健康检查 | http://localhost:8000/health | 服务健康状态 |

## 本地开发

### 后端开发

```bash
# 安装依赖
cd backend
pip install -r requirements.txt

# 配置环境
cp .env.example .env

# 运行数据库迁移
alembic upgrade head

# 启动开发服务器
uvicorn app.main:app --reload --port 8000

# 启动Celery Worker
celery -A app.tasks.celery_app worker --loglevel=info

# 启动Celery Beat
celery -A app.tasks.celery_app beat --loglevel=info
```

### 前端开发

```bash
# 安装依赖
cd frontend
npm install

# 配置环境
cp .env.local.example .env.local

# 启动开发服务器
npm run dev
```

## 生产部署

### Docker Compose 部署

1. 修改 `docker/docker-compose.full.yml` 配置 (完整 6 服务版本)
2. 使用生产配置启动:

```bash
docker-compose -f docker/docker-compose.full.yml up -d
```

### 使用托管数据库服务

#### PostgreSQL RDS/Aurora

修改 `.env`:

```env
DATABASE_URL=postgresql://user:password@host:5432/dbname
```

从 docker-compose 中移除 postgres 服务:

```yaml
# docker-compose.yml
services:
  backend:
    # ...
    depends_on:
      - redis
      # 移除 postgres
```

#### Redis ElastiCache

修改 `.env`:

```env
REDIS_URL=redis://host:6379/0
```

从 docker-compose 中移除 redis 服务。

### 反向代理配置 (Nginx)

```nginx
upstream backend {
    server localhost:8000;
}

upstream frontend {
    server localhost:3000;
}

server {
    listen 80;
    server_name your-domain.com;

    # 前端
    location / {
        proxy_pass http://frontend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }

    # API
    location /api/ {
        proxy_pass http://backend;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }

    # API文档
    location /docs {
        proxy_pass http://backend;
        proxy_set_header Host $host;
    }
}
```

### SSL/TLS 配置

```bash
# 使用 Let's Encrypt
sudo certbot --nginx -d your-domain.com
```

### 健康检查

```bash
# 后端健康检查
curl http://localhost:8000/health

# 预期响应
{
  "status": "healthy",
  "database": "connected",
  "redis": "connected"
}
```

### 日志管理

```bash
# 查看所有日志
docker-compose logs

# 查看特定服务日志
docker-compose logs backend
docker-compose logs celery_worker

# 跟踪日志
docker-compose logs -f backend
```

### 备份与恢复

```bash
# 备份数据库
docker-compose exec postgres pg_dump -U postgres aggregator > backup.sql

# 恢复数据库
docker-compose exec -T postgres psql -U postgres aggregator < backup.sql
```

## 监控

### 查看服务状态

```bash
docker-compose ps
```

### 查看资源使用

```bash
docker stats
```

### Celery 任务监控

```bash
# 安装 flower
pip install flower

# 启动监控
celery -A app.tasks.celery_app flower
```

访问 http://localhost:5555 查看 Celery 任务状态。

## 故障排查

### 常见问题

#### 数据库连接失败

错误: `could not connect to server: Connection refused`

解决:
1. 检查 PostgreSQL 容器状态: `docker-compose ps postgres`
2. 查看日志: `docker-compose logs postgres`
3. 等待健康检查完成

#### Celery 任务不执行

解决:
1. 检查 Redis 连接
2. 查看 worker 日志: `docker-compose logs celery_worker`
3. 确认 broker 配置正确

#### 前端无法连接后端

解决:
1. 检查 CORS 配置
2. 确认后端服务运行: `curl http://localhost:8000/health`
3. 检查 NEXT_PUBLIC_API_URL 配置

### 重启服务

```bash
# 重启所有服务
docker-compose restart

# 重启特定服务
docker-compose restart backend
```

### 清理和重建

```bash
# 停止并删除容器
docker-compose down

# 删除数据卷 (警告: 会删除所有数据)
docker-compose down -v

# 重建并启动
docker-compose up -d --build
```

## 更新部署

```bash
# 拉取最新代码
git pull

# 重建镜像
docker-compose build

# 重启服务
docker-compose up -d

# 运行数据库迁移
docker-compose exec backend alembic upgrade head
```

## 安全建议

1. **不要将 .env 文件提交到版本控制**
2. **使用强密码和密钥**
3. **启用 SSL/TLS**
4. **配置防火墙规则**
5. **定期更新依赖**
6. **启用 API 认证** (生产环境)
7. **配置速率限制**
8. **定期备份**

## 性能优化

1. **数据库连接池调优**
2. **Redis 缓存配置**
3. **Celery Worker 并发数**
4. **日志级别调整**
5. **静态资源 CDN**

## 扩展阅读

- [配置说明](./configuration.md)
- [API文档](./api.md)
- [故障排查](./troubleshooting.md)
