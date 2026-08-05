.PHONY: help build up down restart logs shell test clean backup restore

# Default target
help:
	@echo "Available commands:"
	@echo "  make build        - Build Docker images"
	@echo "  make up           - Start all services"
	@echo "  make dev          - Start with hot-reload"
	@echo "  make down         - Stop all services"
	@echo "  make restart      - Restart all services"
	@echo "  make logs         - View logs from all services"
	@echo "  make ps           - Show running services"
	@echo "  make shell        - Open backend shell"
	@echo "  make test         - Run backend tests"
	@echo "  make migrate      - Run database migrations"
	@echo "  make backup       - Backup database"
	@echo "  make restore      - Restore database"
	@echo "  make clean        - Remove containers and volumes"
	@echo "  make prune        - Remove unused Docker resources"

# Build images
build:
	cd docker && docker-compose build

# Start services
up:
	cd docker && docker-compose up -d

# Start with hot-reload (full stack: postgres + redis + backend + celery + frontend)
# Note: docker-compose.yml is data-layer only (postgres + redis); the full stack
# with hot-reload bind mounts lives in docker-compose.full.yml.
dev:
	cd docker && docker-compose -f docker-compose.full.yml up

# Stop services
down:
	cd docker && docker-compose down

# Restart services
restart:
	cd docker && docker-compose restart

# View logs
logs:
	cd docker && docker-compose logs -f

# Show running services
ps:
	cd docker && docker-compose ps

# Backend shell
shell:
	cd docker && docker-compose exec backend bash

# Run tests
test:
	cd docker && docker-compose exec backend pytest

# Run migrations
migrate:
	cd docker && docker-compose exec backend alembic upgrade head

# Backup database
backup:
	cd docker && docker-compose exec postgres pg_dump -U postgres info_aggregator > backup_$$(date +%Y%m%d_%H%M%S).sql

# Restore database
restore:
	@echo "Usage: make restore FILE=backup.sql"
	cd docker && docker-compose exec -T postgres psql -U postgres info_aggregator < $(FILE)

# Clean up containers and volumes
clean:
	cd docker && docker-compose down -v

# Prune unused Docker resources
prune:
	docker system prune -a

# Install dependencies
install:
	cd backend && pip install -r requirements/requirements.txt
	cd frontend && npm install

# Format code
format:
	cd backend && black app/ tests/
	cd frontend && npm run lint:fix

# Lint code
lint:
	cd backend && black --check app/ tests/
	cd backend && ruff check app/ tests/
	cd frontend && npm run lint
