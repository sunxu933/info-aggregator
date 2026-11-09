# 微信云托管容器 — 单容器多进程: redis + celery worker + celery beat + uvicorn
# 构建 (在 backend/ 目录): docker build -f deploy/cloud/Dockerfile -t info-aggregator-cloud .
FROM python:3.12-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright

# redis-server (celery broker/缓存, 容器内回环) + supervisor (多进程托管)
RUN apt-get update \
    && apt-get install -y --no-install-recommends redis-server supervisor curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements/requirements.txt ./requirements/
RUN pip install -r requirements/requirements.txt \
    && python -m playwright install --with-deps chromium

COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./alembic.ini

COPY deploy/cloud/supervisord.conf /etc/supervisor/conf.d/supervisord.conf
COPY deploy/cloud/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

# 微信云托管「监听端口」须与此一致 (或设置 PORT 环境变量)
ENV PORT=9000
EXPOSE 9000

ENTRYPOINT ["/entrypoint.sh"]
CMD ["/usr/bin/supervisord", "-c", "/etc/supervisor/conf.d/supervisord.conf"]
