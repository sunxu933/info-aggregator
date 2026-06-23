# Docker Deployment Guide

This guide covers deploying the Info Aggregator platform using Docker and Docker Compose.

## Prerequisites

- Docker 20.10+
- Docker Compose 2.0+
- At least 4GB RAM available for Docker

## Quick Start

### 1. Environment Configuration

Copy the example environment file and configure it:

```bash
cd docker
cp .env.example .env
```

Edit `.env` with your configuration:

```env
# PostgreSQL
POSTGRES_PASSWORD=your_secure_password

# Embedding model configuration
EMBEDDING_PROVIDER=jina
EMBEDDING_API_KEY=your_jina_api_key

# Scoring model configuration
SCORING_PROVIDER=deepseek
SCORING_API_KEY=your_deepseek_api_key

# Google Search (optional)
GOOGLE_API_KEY=
GOOGLE_SEARCH_ENGINE_ID=

# JWT secret key
SECRET_KEY=your-secret-key-here
```

### 2. Build and Start Services

From the project root:

```bash
# Build and start all services
cd docker
docker-compose up -d

# View logs
docker-compose logs -f

# Check service status
docker-compose ps
```

### 3. Access the Application

- **Frontend**: http://localhost:3000
- **Backend API**: http://localhost:8000
- **API Documentation**: http://localhost:8000/docs
- **PostgreSQL**: localhost:5432
- **Redis**: localhost:6379

## Services

The docker-compose setup includes:

| Service | Description | Ports |
|---------|-------------|-------|
| postgres | PostgreSQL with pgvector | 5432 |
| redis | Redis cache and queue | 6379 |
| backend | FastAPI backend | 8000 |
| celery_worker | Async task processor | - |
| celery_beat | Scheduled task scheduler | - |
| frontend | Next.js frontend | 3000 |

## Development Workflow

### Local Development with Hot Reload

For development with hot-reload, use the override file:

```bash
docker-compose -f docker-compose.yml -f docker-compose.override.yml up
```

The override configuration mounts source code directories and enables hot-reload.

### Running Commands in Containers

```bash
# Backend shell
docker-compose exec backend bash

# Run backend tests
docker-compose exec backend pytest

# Run database migrations
docker-compose exec backend alembic upgrade head

# Frontend shell
docker-compose exec frontend sh

# Redis CLI
docker-compose exec redis redis-cli

# PostgreSQL
docker-compose exec postgres psql -U postgres -d info_aggregator
```

## Production Deployment

### Security Considerations

1. Change all default passwords in `.env`
2. Use strong random values for `SECRET_KEY`
3. Restrict port exposure in production
4. Enable HTTPS/TLS
5. Regularly update base images

### Resource Limits

Add resource limits to docker-compose.yml for production:

```yaml
services:
  backend:
    deploy:
      resources:
        limits:
          cpus: '2'
          memory: 2G
        reservations:
          cpus: '1'
          memory: 1G
```

### Using External Services

For production, consider using managed services:

- Use AWS RDS or Cloud SQL for PostgreSQL
- Use ElastiCache or Redis Cloud for Redis
- Use S3 or similar for static file storage

### Scaling

Scale stateless services:

```bash
# Scale backend
docker-compose up -d --scale backend=3

# Scale Celery workers
docker-compose up -d --scale celery_worker=3
```

## Maintenance

### Database Backup

```bash
# Backup
docker-compose exec postgres pg_dump -U postgres info_aggregator > backup.sql

# Restore
docker-compose exec -T postgres psql -U postgres info_aggregator < backup.sql
```

### Viewing Logs

```bash
# All services
docker-compose logs

# Specific service
docker-compose logs backend

# Follow logs
docker-compose logs -f celery_worker

# Last 100 lines
docker-compose logs --tail=100 backend
```

### Restarting Services

```bash
# Restart all
docker-compose restart

# Restart specific service
docker-compose restart backend
```

### Cleanup

```bash
# Stop all services
docker-compose down

# Stop and remove volumes (WARNING: deletes data)
docker-compose down -v

# Remove old images
docker image prune -a
```

## Troubleshooting

### Container Won't Start

Check logs:
```bash
docker-compose logs [service_name]
```

### Database Connection Errors

1. Verify PostgreSQL is healthy:
```bash
docker-compose ps postgres
```

2. Check DATABASE_URL in backend environment

3. Verify init.sql executed correctly:
```bash
docker-compose exec postgres psql -U postgres -d info_aggregator -c "\dt"
```

### Redis Connection Errors

```bash
# Test Redis connection
docker-compose exec redis redis-cli ping
# Should return PONG
```

### Build Errors

1. Clear build cache:
```bash
docker-compose build --no-cache
```

2. Check disk space:
```bash
docker system df
```

3. Clean up:
```bash
docker system prune -a
```

### Port Conflicts

If ports are already in use, modify them in docker-compose.yml:

```yaml
services:
  postgres:
    ports:
      - "5433:5432"  # Use 5433 instead
```

## Monitoring

### Health Checks

Check service health:
```bash
docker-compose ps
```

### Resource Usage

```bash
docker stats
```

## Advanced Configuration

### Custom Networks

```yaml
networks:
  frontend:
    driver: bridge
  backend:
    driver: bridge
    internal: true  # No internet access

services:
  frontend:
    networks:
      - frontend

  backend:
    networks:
      - frontend
      - backend
```

### Environment-Specific Configs

Create separate compose files:

```bash
docker-compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

## Support

For issues and questions:
- Check container logs first
- Review service health status
- Verify environment configuration
- Check network connectivity between services
