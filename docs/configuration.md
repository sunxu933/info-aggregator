# 配置说明

本文档详细说明 info-aggregator 项目的所有配置选项。

## 环境变量

### 数据库配置

| 变量名 | 说明 | 默认值 | 必需 |
|--------|------|--------|------|
| `DATABASE_URL` | PostgreSQL 连接字符串 | postgresql://postgres:postgres@postgres:5432/aggregator | 否 |
| `DB_HOST` | 数据库主机 | postgres | 否 |
| `DB_PORT` | 数据库端口 | 5432 | 否 |
| `DB_NAME` | 数据库名称 | aggregator | 否 |
| `DB_USER` | 数据库用户 | postgres | 否 |
| `DB_PASSWORD` | 数据库密码 | postgres | 否 |

### Redis 配置

| 变量名 | 说明 | 默认值 | 必需 |
|--------|------|--------|------|
| `REDIS_URL` | Redis 连接字符串 | redis://redis:6379/0 | 否 |
| `REDIS_HOST` | Redis 主机 | redis | 否 |
| `REDIS_PORT` | Redis 端口 | 6379 | 否 |
| `REDIS_DB` | Redis 数据库编号 | 0 | 否 |

### 嵌入模型配置

嵌入模型用于将文章内容转换为向量，支持相似度计算。

#### Jina AI (推荐)

```env
EMBEDDING_PROVIDER=jina
EMBEDDING_API_KEY=jina_xxx
EMBEDDING_MODEL=jina-embeddings-v2-base-zh
```

**规格:**
- 向量维度: 768
- 免费额度: 100万 tokens/月
- 超出后: $0.10/百万 tokens
- 适合: 中文文本

**获取 API Key:**
1. 访问 https://jina.ai/
2. 注册账号
3. 在 Settings > API Keys 创建密钥

#### 智谱AI (GLM)

```env
EMBEDDING_PROVIDER=zhipu
EMBEDDING_API_KEY=zhipu_xxx
EMBEDDING_MODEL=embedding-3
```

**规格:**
- 向量维度: 1024
- 免费额度: 25万 tokens/天
- 适合: 中英文混合文本

**获取 API Key:**
1. 访问 https://open.bigmodel.cn/
2. 注册账号
3. 在 API Keys 页面创建密钥

#### OpenAI

```env
EMBEDDING_PROVIDER=openai
EMBEDDING_API_KEY=sk-xxx
EMBEDDING_MODEL=text-embedding-3-small
```

**规格:**
- 向量维度: 1536
- 成本: $0.02/百万 tokens
- 适合: 英文为主

### 评分模型配置

评分模型用于对文章进行深度分析，计算深度分数、独特性分数和相关性分数。

#### DeepSeek (推荐)

```env
SCORING_PROVIDER=deepseek
SCORING_API_KEY=deepseek_xxx
SCORING_MODEL=deepseek-v4-pro
SCORING_DAILY_LIMIT=200
```

**规格:**
- 上下文: 128K tokens
- 成本: ~0.01元/篇
- 每日限制: 200 次
- 适合: 中文内容深度分析

**获取 API Key:**
1. 访问 https://platform.deepseek.com/
2. 注册账号
3. 在 API Keys 页面创建密钥

#### Kimi (Moonshot AI)

```env
SCORING_PROVIDER=kimi
SCORING_API_KEY=kimi_xxx
SCORING_MODEL=moonshot-v1-128k
SCORING_DAILY_LIMIT=100
```

**规格:**
- 上下文: 128K tokens
- 成本: ~0.012元/千tokens
- 适合: 长文本分析

**获取 API Key:**
1. 访问 https://platform.moonshot.cn/
2. 注册账号
3. 在 API Keys 页面创建密钥

#### Claude (Anthropic)

```env
SCORING_PROVIDER=claude
SCORING_API_KEY=sk-ant-xxx
SCORING_MODEL=claude-3-5-sonnet-20241022
SCORING_DAILY_LIMIT=50
```

**规格:**
- 上下文: 200K tokens
- 成本: $3/百万tokens (输入)
- 适合: 复杂分析任务

### RSS 解析配置

```env
# RSS解析超时时间 (秒)
RSS_TIMEOUT=30

# RSS解析最大文章数
RSS_MAX_ITEMS=100

# RSS解析User-Agent
RSS_USER_AGENT=InfoAggregator/1.0
```

### Celery 配置

```env
# Celery Broker URL
CELERY_BROKER_URL=redis://redis:6379/0

# Celery Result Backend
CELERY_RESULT_BACKEND=redis://redis:6379/0

# 任务执行超时 (秒)
CELERY_TASK_TIMEOUT=600

# 任务软超时 (秒)
CELERY_TASK_SOFT_TIMEOUT=540
```

### API 服务配置

```env
# API Host
API_HOST=0.0.0.0

# API Port
API_PORT=8000

# CORS允许的源
CORS_ORIGINS=["http://localhost:3000", "http://localhost:8000"]

# API密钥 (可选)
API_KEY=your-secret-key
```

### 前端配置

```env
# API地址
NEXT_PUBLIC_API_URL=http://localhost:8000

# 站点名称
NEXT_PUBLIC_SITE_NAME=InfoAggregator

# 站点描述
NEXT_PUBLIC_SITE_DESCRIPTION=智能信息聚合平台
```

### 日志配置

```env
# 日志级别 (DEBUG/INFO/WARNING/ERROR/CRITICAL)
LOG_LEVEL=INFO

# 日志格式
LOG_FORMAT=%(asctime)s - %(name)s - %(levelname)s - %(message)s
```

## 配置文件

### docker-compose.yml

Docker Compose 配置文件，定义所有服务及其依赖关系。

**服务说明:**

| 服务 | 镜像 | 端口 | 说明 |
|------|------|------|------|
| postgres | postgres:15 | 5432 | PostgreSQL 数据库 |
| redis | redis:7 | 6379 | Redis 缓存和消息队列 |
| backend | info-aggregator-backend | 8000 | FastAPI 后端 |
| frontend | info-aggregator-frontend | 3000 | Next.js 前端 |
| celery_worker | info-aggregator-backend | - | 异步任务处理器 |
| celery_beat | info-aggregator-backend | - | 定时任务调度器 |

### Dockerfile

#### 后端 Dockerfile

```dockerfile
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

#### 前端 Dockerfile

```dockerfile
FROM node:20-alpine AS builder

WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM node:20-alpine

WORKDIR /app

COPY --from=builder /app/public ./public
COPY --from=builder /app/.next ./.next
COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/package.json ./package.json

EXPOSE 3000

CMD ["npm", "start"]
```

### Alembic 配置

数据库迁移配置位于 `alembic.ini` 和 `alembic/` 目录。

**运行迁移:**

```bash
# 升级到最新版本
alembic upgrade head

# 回滚一个版本
alembic downgrade -1

# 查看当前版本
alembic current

# 查看迁移历史
alembic history
```

### Pydantic 配置

后端使用 Pydantic 进行配置验证，配置类定义在 `app/config.py`:

```python
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    database_url: str = "postgresql://postgres:postgres@postgres:5432/aggregator"
    redis_url: str = "redis://redis:6379/0"
    embedding_provider: str = "jina"
    embedding_api_key: str = ""
    embedding_model: str = "jina-embeddings-v2-base-zh"
    scoring_provider: str = "deepseek"
    scoring_api_key: str = ""
    scoring_model: str = "deepseek-v4-pro"
    scoring_daily_limit: int = 200

    class Config:
        env_file = ".env"

settings = Settings()
```

## 评分标准配置

### 深度分数 (Depth Score)

衡量文章内容的技术深度和专业性。

**评分维度:**
1. 技术细节 (0-30分)
2. 数据支撑 (0-25分)
3. 实用价值 (0-25分)
4. 原创见解 (0-20分)

**总分范围:** 0-100

### 独特性分数 (Uniqueness Score)

衡量文章内容的独特性和差异化。

**评分维度:**
1. 观点新颖性 (0-40分)
2. 内容稀缺性 (0-30分)
3. 信息密度 (0-30分)

**总分范围:** 0-100

### 相关性分数 (Relevance Score)

衡量文章与领域的相关程度。

**评分维度:**
1. 主题相关性 (0-50分)
2. 关键词匹配 (0-30分)
3. 时效性 (0-20分)

**总分范围:** 0-100

## 完整 .env.example

```env
# Database
DATABASE_URL=postgresql://postgres:postgres@postgres:5432/aggregator
DB_HOST=postgres
DB_PORT=5432
DB_NAME=aggregator
DB_USER=postgres
DB_PASSWORD=postgres

# Redis
REDIS_URL=redis://redis:6379/0
REDIS_HOST=redis
REDIS_PORT=6379
REDIS_DB=0

# Embedding Model
EMBEDDING_PROVIDER=jina
EMBEDDING_API_KEY=
EMBEDDING_MODEL=jina-embeddings-v2-base-zh

# Scoring Model
SCORING_PROVIDER=deepseek
SCORING_API_KEY=
SCORING_MODEL=deepseek-v4-pro
SCORING_DAILY_LIMIT=200

# RSS Parser
RSS_TIMEOUT=30
RSS_MAX_ITEMS=100
RSS_USER_AGENT=InfoAggregator/1.0

# Celery
CELERY_BROKER_URL=redis://redis:6379/0
CELERY_RESULT_BACKEND=redis://redis:6379/0
CELERY_TASK_TIMEOUT=600
CELERY_TASK_SOFT_TIMEOUT=540

# API
API_HOST=0.0.0.0
API_PORT=8000
CORS_ORIGINS=["http://localhost:3000", "http://localhost:8000"]
API_KEY=

# Logging
LOG_LEVEL=INFO
LOG_FORMAT=%(asctime)s - %(name)s - %(levelname)s - %(message)s
```

## 配置验证

启动服务前，确保所有必需的环境变量已设置:

```bash
# Python 脚本验证
python -c "
from app.config import settings
print('Database URL:', settings.database_url)
print('Embedding Provider:', settings.embedding_provider)
print('Scoring Provider:', settings.scoring_provider)
print('API Key configured:', bool(settings.embedding_api_key and settings.scoring_api_key))
"
```

## 最佳实践

1. **永远不要将 .env 文件提交到版本控制**
2. **为不同环境使用不同的配置文件** (.env.development, .env.production)
3. **使用强密码和随机密钥**
4. **定期轮换 API 密钥**
5. **监控 API 使用量，避免超额费用**
6. **在生产环境使用托管数据库服务**
7. **启用日志记录以便调试**

## 扩展阅读

- [部署指南](./deployment.md)
- [API文档](./api.md)
- [故障排查](./troubleshooting.md)
