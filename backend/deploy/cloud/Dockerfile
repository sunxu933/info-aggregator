# 微信云托管容器 — 单容器多进程: redis + celery worker + celery beat + uvicorn
#
# 镜像瘦身说明 (云托管镜像仓库对大层推送易超时):
# - 不装 playwright 浏览器 (web_worker 缺浏览器时自动降级 httpx-only 抓取)
# - pip 依赖分多个 RUN 安装, 大依赖各自成层, 推送可并发且单层小
# 构建 (zip 根含本 Dockerfile): 云托管「手动上传代码包」流水线直接构建
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1

# redis-server (celery broker/缓存, 容器内回环) + supervisor (多进程托管)
RUN apt-get update \
    && apt-get install -y --no-install-recommends redis-server supervisor curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements/requirements.txt ./requirements/

# Web 框架与基础
RUN pip install --no-cache-dir \
    "fastapi>=0.104.0" \
    "uvicorn[standard]>=0.24.0" \
    "pydantic>=2.5.0" \
    "pydantic-settings>=2.1.0" \
    "email-validator>=2.0.0" \
    python-dotenv \
    nest-asyncio

# 数据库栈
RUN pip install --no-cache-dir \
    "sqlalchemy>=2.0.0" \
    "asyncpg>=0.29.0" \
    "psycopg[pool]>=3.1.0" \
    "pgvector>=0.2.0" \
    "alembic>=1.12.0"

# 队列与缓存
RUN pip install --no-cache-dir "redis>=5.0.0" "celery>=5.3.0"

# 机器学习 (title 去重 Tfidf, 最大的依赖单独成层)
RUN pip install --no-cache-dir "scikit-learn>=1.3.0"

# 内容抓取 (playwright 仅装包不下浏览器; 缺浏览器时 web_worker 降级 httpx)
RUN pip install --no-cache-dir \
    "feedparser>=6.0.0" \
    "trafilatura>=1.6.0" \
    "httpx[brotli]>=0.25.0" \
    "beautifulsoup4>=4.12.0" \
    "playwright>=1.40.0" \
    "requests>=2.31.0" \
    networkx

# 安全与限流
RUN pip install --no-cache-dir \
    "python-jose[cryptography]>=3.3.0" \
    "bcrypt>=4.0.0" \
    "slowapi>=0.1.9"

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./alembic.ini
COPY deploy/cloud/migrate_once.py /app/deploy/cloud/migrate_once.py

COPY deploy/cloud/supervisord.conf /etc/supervisor/conf.d/supervisord.conf
COPY deploy/cloud/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# 微信云托管「监听端口」须与此一致 (或设置 PORT 环境变量)
ENV PORT=9000
EXPOSE 9000

ENTRYPOINT ["/entrypoint.sh"]
CMD ["/usr/bin/supervisord", "-c", "/etc/supervisor/conf.d/supervisord.conf"]
