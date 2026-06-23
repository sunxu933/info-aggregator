# Info Aggregator Backend

AI-powered information aggregation platform with LLM-based quality scoring.

## Technology Stack

- **Framework**: FastAPI 0.104+
- **Database**: PostgreSQL with SQLAlchemy 2.0 (async)
- **Vector Search**: pgvector for semantic similarity
- **Cache/Queue**: Redis + Celery
- **LLM**: OpenAI API for quality scoring
- **Content Fetching**: Trafilatura, Playwright, Scrapy
- **Testing**: pytest with async support

## Project Structure

```
backend/
├── app/
│   ├── api/              # FastAPI routes
│   │   └── routers/      # API endpoint modules
│   ├── core/             # Core configuration
│   ├── db/               # Database session management
│   ├── models/           # SQLAlchemy ORM models
│   ├── schemas/          # Pydantic validation schemas
│   ├── services/         # Business logic
│   │   ├── source_discovery/
│   │   ├── source_management/
│   │   ├── content_fetcher/
│   │   ├── quality_scorer/
│   │   └── llm_scoring/
│   ├── tasks/            # Celery background tasks
│   ├── utils/            # Utility functions
│   └── main.py           # FastAPI application factory
├── tests/                # Test suite
├── alembic/              # Database migrations
├── requirements/         # Python dependencies
├── .env.example          # Environment variables template
├── pyproject.toml        # Project configuration
└── alembic.ini           # Alembic configuration
```

## Quick Start

### Prerequisites

- Python 3.11+
- PostgreSQL 14+ with pgvector extension
- Redis 6+
- OpenAI API key

### Installation

```bash
# Install dependencies
pip install -r requirements/requirements.txt

# Install Playwright browsers
playwright install

# Copy environment template
cp .env.example .env
# Edit .env with your configuration

# Run database migrations
alembic upgrade head
```

### Running the Application

```bash
# Start FastAPI server
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Start Celery worker
celery -A app.tasks.celery_app worker --loglevel=info

# Start Celery beat (scheduler)
celery -A app.tasks.celery_app beat --loglevel=info
```

## API Documentation

Once running, access:
- Interactive API docs: http://localhost:8000/docs
- ReDoc docs: http://localhost:8000/redoc
- Health check: http://localhost:8000/health

## Development

### Code Quality

```bash
# Format code
black app/ tests/

# Lint
ruff check app/ tests/

# Type check
mypy app/
```

### Testing

```bash
# Run all tests
pytest

# Run with coverage
pytest --cov=app --cov-report=html

# Run specific test file
pytest tests/test_api.py
```

### Database Migrations

```bash
# Create new migration
alembic revision --autogenerate -m "description"

# Apply migrations
alembic upgrade head

# Rollback migration
alembic downgrade -1
```

## Configuration

Key environment variables (see `.env.example`):

| Variable | Description | Default |
|----------|-------------|---------|
| `DATABASE_URL` | PostgreSQL connection URL | postgresql+asyncpg://... |
| `REDIS_URL` | Redis connection URL | redis://localhost:6379/0 |
| `OPENAI_API_KEY` | OpenAI API key for LLM scoring | - |
| `CELERY_BROKER_URL` | Celery broker | redis://localhost:6379/1 |
| `SECRET_KEY` | JWT secret key | change-in-production |

## Architecture Overview

### Service Modules

- **Source Discovery**: Discovers new information sources (RSS feeds, blogs, news sites)
- **Content Fetcher**: Fetches and parses content from registered sources
- **Quality Scorer**: Uses LLM to evaluate content quality and relevance
- **LLM Scoring**: OpenAI integration for semantic understanding and scoring

### Background Tasks

Celery tasks run on schedule:
- `discover-sources`: Every 6 hours
- `fetch-content`: Every 15 minutes
- `score-quality`: Every 30 minutes

## License

Apache-2.0
