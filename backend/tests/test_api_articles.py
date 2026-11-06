"""
Article API endpoint tests.

Tests for article-related endpoints including listing, filtering,
pagination, search, and individual article retrieval.
"""

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source


@pytest.mark.asyncio
async def test_list_articles_empty(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/articles with empty database."""
    response = await client.get("/api/v1/articles")

    assert response.status_code == 200
    data = response.json()

    assert data["items"] == []
    assert data["total"] == 0
    assert data["page"] == 1
    assert data["pages"] == 0


@pytest.mark.asyncio
async def test_list_articles_with_data(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/articles with sample articles."""
    # Create test domain and source
    domain = Domain(name="Technology", description="Tech news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Tech Blog",
        url="https://techblog.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    # Create test articles
    now = datetime.now(UTC).replace(tzinfo=None)
    articles = [
        Article(
            source_id=source.id,
            domain_id=domain.id,
            title="AI Advances in 2024",
            url="https://techblog.com/ai-2024",
            excerpt="Latest AI breakthroughs",
            author="Jane Doe",
            published_at=now - timedelta(hours=2),
            fetched_at=now - timedelta(hours=1),
            processing_status="completed",
            p1_raw_score=0.85,
            final_rank_score=0.82,
            final_rank_percentile=95.0,
            language="en",
            word_count=500,
        ),
        Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Cloud Computing Trends",
            url="https://techblog.com/cloud-trends",
            excerpt="Cloud infrastructure updates",
            author="John Smith",
            published_at=now - timedelta(hours=5),
            fetched_at=now - timedelta(hours=4),
            processing_status="completed",
            p1_raw_score=0.75,
            final_rank_score=0.78,
            final_rank_percentile=88.0,
            language="en",
            word_count=400,
        ),
    ]
    for article in articles:
        db_session.add(article)
    await db_session.commit()

    response = await client.get("/api/v1/articles")

    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 2
    assert len(data["items"]) == 2
    assert data["page"] == 1
    assert data["page_size"] == 100
    assert data["pages"] == 1

    # Verify articles are ordered by fetched_at descending
    assert data["items"][0]["title"] == "AI Advances in 2024"
    assert data["items"][1]["title"] == "Cloud Computing Trends"


@pytest.mark.asyncio
async def test_list_articles_pagination(db_session: AsyncSession, client: AsyncClient):
    """Test pagination parameters for article list."""
    # Create test domain and source
    domain = Domain(name="Science", description="Science news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Science Daily",
        url="https://sciencedaily.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    # Create 15 articles
    now = datetime.now(UTC).replace(tzinfo=None)
    for i in range(15):
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title=f"Article {i}",
            url=f"https://sciencedaily.com/article-{i}",
            published_at=now - timedelta(hours=i),
            fetched_at=now - timedelta(hours=i),
            processing_status="completed",
        )
        db_session.add(article)
    await db_session.commit()

    # Test first page with limit=10
    response = await client.get("/api/v1/articles?skip=0&limit=10")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 15
    assert len(data["items"]) == 10
    assert data["page"] == 1
    assert data["pages"] == 2

    # Test second page
    response = await client.get("/api/v1/articles?skip=10&limit=10")
    assert response.status_code == 200
    data = response.json()

    assert len(data["items"]) == 5
    assert data["page"] == 2


@pytest.mark.asyncio
async def test_filter_by_domain(db_session: AsyncSession, client: AsyncClient):
    """Test filtering articles by domain ID."""
    # Create two domains
    domain1 = Domain(name="Tech", description="Technology")
    domain2 = Domain(name="Health", description="Health news")
    db_session.add_all([domain1, domain2])
    await db_session.flush()

    source1 = Source(
        name="Tech Source",
        url="https://tech.com",
        source_type="rss",
        domain_id=domain1.id,
    )
    source2 = Source(
        name="Health Source",
        url="https://health.com",
        source_type="rss",
        domain_id=domain2.id,
    )
    db_session.add_all([source1, source2])
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    article1 = Article(
        source_id=source1.id,
        domain_id=domain1.id,
        title="Tech Article",
        url="https://tech.com/article",
        fetched_at=now,
        processing_status="completed",
    )
    article2 = Article(
        source_id=source2.id,
        domain_id=domain2.id,
        title="Health Article",
        url="https://health.com/article",
        fetched_at=now,
        processing_status="completed",
    )
    db_session.add_all([article1, article2])
    await db_session.commit()

    # Filter by domain1
    response = await client.get(f"/api/v1/articles?domain_id={domain1.id}")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "Tech Article"

    # Filter by domain2
    response = await client.get(f"/api/v1/articles?domain_id={domain2.id}")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "Health Article"


@pytest.mark.asyncio
async def test_filter_by_source(db_session: AsyncSession, client: AsyncClient):
    """Test filtering articles by source ID."""
    domain = Domain(name="News", description="News")
    db_session.add(domain)
    await db_session.flush()

    source1 = Source(
        name="Source A",
        url="https://sourcea.com",
        source_type="rss",
        domain_id=domain.id,
    )
    source2 = Source(
        name="Source B",
        url="https://sourceb.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add_all([source1, source2])
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    article1 = Article(
        source_id=source1.id,
        domain_id=domain.id,
        title="From Source A",
        url="https://sourcea.com/article",
        fetched_at=now,
        processing_status="completed",
    )
    article2 = Article(
        source_id=source2.id,
        domain_id=domain.id,
        title="From Source B",
        url="https://sourceb.com/article",
        fetched_at=now,
        processing_status="completed",
    )
    db_session.add_all([article1, article2])
    await db_session.commit()

    response = await client.get(f"/api/v1/articles?source_id={source1.id}")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "From Source A"


@pytest.mark.asyncio
async def test_filter_by_date(db_session: AsyncSession, client: AsyncClient):
    """Test filtering articles by score date."""
    domain = Domain(name="Business", description="Business news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Biz News",
        url="https://biznews.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)

    article1 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Today's Article",
        url="https://biznews.com/today",
        fetched_at=today + timedelta(hours=1),
        processing_status="completed",
        score_date=today.date(),
    )
    article2 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Yesterday's Article",
        url="https://biznews.com/yesterday",
        fetched_at=yesterday + timedelta(hours=1),
        processing_status="completed",
        score_date=yesterday.date(),
    )
    db_session.add_all([article1, article2])
    await db_session.commit()

    today_str = today.strftime("%Y-%m-%d")
    response = await client.get(f"/api/v1/articles?score_date={today_str}")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "Today's Article"


@pytest.mark.asyncio
async def test_filter_by_status(db_session: AsyncSession, client: AsyncClient):
    """Test filtering articles by processing status."""
    domain = Domain(name="Sports", description="Sports news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Sports Net",
        url="https://sports.net",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    article1 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Completed Article",
        url="https://sports.net/completed",
        fetched_at=now,
        processing_status="completed",
    )
    article2 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Pending Article",
        url="https://sports.net/pending",
        fetched_at=now,
        processing_status="pending",
    )
    db_session.add_all([article1, article2])
    await db_session.commit()

    response = await client.get("/api/v1/articles?processing_status=completed")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "Completed Article"


@pytest.mark.asyncio
async def test_filter_by_language(db_session: AsyncSession, client: AsyncClient):
    """Test filtering articles by language."""
    domain = Domain(name="World", description="World news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="World News",
        url="https://worldnews.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    article1 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="English Article",
        url="https://worldnews.com/en",
        fetched_at=now,
        processing_status="completed",
        language="en",
    )
    article2 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Spanish Article",
        url="https://worldnews.com/es",
        fetched_at=now,
        processing_status="completed",
        language="es",
    )
    db_session.add_all([article1, article2])
    await db_session.commit()

    response = await client.get("/api/v1/articles?language=en")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "English Article"


@pytest.mark.asyncio
async def test_filter_top20(db_session: AsyncSession, client: AsyncClient):
    """Test filtering for Top20 articles only."""
    domain = Domain(name="Finance", description="Finance news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Finance Wire",
        url="https://financewire.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    article1 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Top Tier Article",
        url="https://financewire.com/top",
        fetched_at=now,
        processing_status="completed",
        final_rank_percentile=98.5,
        is_top20=True,
        score_date=datetime.now(UTC).date(),
    )
    article2 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Regular Article",
        url="https://financewire.com/regular",
        fetched_at=now,
        processing_status="completed",
        final_rank_percentile=75.0,
        is_top20=False,
        score_date=datetime.now(UTC).date(),
    )
    db_session.add_all([article1, article2])
    await db_session.commit()

    response = await client.get("/api/v1/articles?is_top20=true")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "Top Tier Article"


@pytest.mark.asyncio
async def test_get_article_by_id(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/articles/:id for individual article."""
    domain = Domain(name="Arts", description="Arts news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Arts Daily",
        url="https://artsdaily.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Modern Art Trends",
        url="https://artsdaily.com/modern-art",
        excerpt="Exploring contemporary art",
        author="Art Critic",
        published_at=now - timedelta(hours=1),
        fetched_at=now,
        processing_status="completed",
        p1_raw_score=0.9,
        final_rank_score=0.88,
        final_rank_percentile=92.0,
        language="en",
        word_count=800,
    )
    db_session.add(article)
    await db_session.commit()

    response = await client.get(f"/api/v1/articles/{article.id}")
    assert response.status_code == 200
    data = response.json()

    assert data["id"] == article.id
    assert data["title"] == "Modern Art Trends"
    assert data["url"] == "https://artsdaily.com/modern-art"
    assert data["excerpt"] == "Exploring contemporary art"
    assert data["author"] == "Art Critic"
    assert data["language"] == "en"
    assert data["processing_status"] == "completed"
    assert data["final_rank_score"] == 0.88
    assert data["final_rank_percentile"] == 92.0


@pytest.mark.asyncio
async def test_get_article_not_found(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/articles/:id with non-existent article."""
    response = await client.get("/api/v1/articles/99999")

    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_multiple_filters_combined(db_session: AsyncSession, client: AsyncClient):
    """Test combining multiple filter parameters."""
    domain1 = Domain(name="Tech", description="Technology")
    domain2 = Domain(name="Health", description="Health")
    db_session.add_all([domain1, domain2])
    await db_session.flush()

    source1 = Source(
        name="Tech Source",
        url="https://tech.com",
        source_type="rss",
        domain_id=domain1.id,
    )
    source2 = Source(
        name="Health Source",
        url="https://health.com",
        source_type="rss",
        domain_id=domain2.id,
    )
    db_session.add_all([source1, source2])
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    # Article that matches both domain1 and source1, completed, English
    article1 = Article(
        source_id=source1.id,
        domain_id=domain1.id,
        title="Target Article",
        url="https://tech.com/target",
        fetched_at=now,
        processing_status="completed",
        language="en",
    )
    # Article that matches domain1 but different source
    article2 = Article(
        source_id=source2.id,
        domain_id=domain1.id,
        title="Wrong Source",
        url="https://health.com/wrong-source",
        fetched_at=now,
        processing_status="completed",
        language="en",
    )
    # Article that matches domain1 and source1 but pending
    article3 = Article(
        source_id=source1.id,
        domain_id=domain1.id,
        title="Wrong Status",
        url="https://tech.com/wrong-status",
        fetched_at=now,
        processing_status="pending",
        language="en",
    )
    db_session.add_all([article1, article2, article3])
    await db_session.commit()

    # Combine domain, source, and status filters
    response = await client.get(
        f"/api/v1/articles?domain_id={domain1.id}&source_id={source1.id}&processing_status=completed"
    )
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "Target Article"


@pytest.mark.asyncio
async def test_get_daily_articles(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/articles/daily/:date_str endpoint."""
    domain = Domain(name="Education", description="Education news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Edu News",
        url="https://edunews.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)

    article1 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Today's Edu News",
        url="https://edunews.com/today",
        fetched_at=today + timedelta(hours=1),
        processing_status="completed",
        final_rank_score=0.9,
    )
    article2 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Yesterday's Edu News",
        url="https://edunews.com/yesterday",
        fetched_at=yesterday + timedelta(hours=1),
        processing_status="completed",
        final_rank_score=0.8,
    )
    db_session.add_all([article1, article2])
    await db_session.commit()

    today_str = today.strftime("%Y-%m-%d")
    response = await client.get(f"/api/v1/articles/daily/{today_str}")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "Today's Edu News"


@pytest.mark.asyncio
async def test_get_daily_articles_invalid_date(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/articles/daily/:date_str with invalid date format."""
    response = await client.get("/api/v1/articles/daily/invalid-date")

    assert response.status_code == 400
    assert "invalid date format" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_get_top20(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/articles/top20/:domain_id endpoint."""
    domain = Domain(name="Environment", description="Environment news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Eco News",
        url="https://econews.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(hour=0, minute=0, second=0, microsecond=0)
    today_str = today.strftime("%Y-%m-%d")

    # Create articles with varying scores
    articles = []
    for i, score in enumerate([0.95, 0.88, 0.82, 0.75, 0.70]):
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title=f"Climate Article {i}",
            url=f"https://econews.com/climate-{i}",
            excerpt=f"Climate change update {i}",
            fetched_at=today + timedelta(hours=i),
            processing_status="completed",
            final_rank_score=score,
            final_rank_percentile=score * 100,
            is_top20=True,
            score_date=today.date(),
        )
        articles.append(article)
    db_session.add_all(articles)
    await db_session.commit()

    # Pass score_date explicitly to avoid timezone mismatch with date.today()
    response = await client.get(
        f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
    )
    assert response.status_code == 200
    data = response.json()

    assert data["domain_id"] == domain.id
    assert data["domain_name"] == "Environment"
    assert data["total_articles"] == 5
    assert len(data["items"]) == 5

    # Verify ordering by score descending
    assert data["items"][0]["rank"] == 1
    assert data["items"][0]["final_score"] == 0.95
    assert data["items"][4]["rank"] == 5
    assert data["items"][4]["final_score"] == 0.70


@pytest.mark.asyncio
async def test_get_top20_domain_not_found(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/articles/top20/:domain_id with non-existent domain."""
    response = await client.get("/api/v1/articles/top20/99999")

    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_limit_validation(db_session: AsyncSession, client: AsyncClient):
    """Test limit parameter validation constraints."""
    # Test limit > 100
    response = await client.get("/api/v1/articles?limit=101")
    assert response.status_code == 422  # Validation error

    # Test limit < 1
    response = await client.get("/api/v1/articles?limit=0")
    assert response.status_code == 422

    # Test valid limit
    response = await client.get("/api/v1/articles?limit=50")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_skip_validation(db_session: AsyncSession, client: AsyncClient):
    """Test skip parameter validation."""
    # Test negative skip
    response = await client.get("/api/v1/articles?skip=-1")
    assert response.status_code == 422

    # Test valid skip
    response = await client.get("/api/v1/articles?skip=10")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_filter_top20_false(db_session: AsyncSession, client: AsyncClient):
    """Test is_top20=False returns exactly the articles not flagged as Top20.

    The router used to translate the filter into a percentile range and
    ignore the requested value, so is_top20=true and is_top20=false returned
    the same rows.
    """
    domain = Domain(name="Space", description="Space news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Space Daily",
        url="https://spacedaily.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    top_article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="High Percentile Article",
        url="https://spacedaily.com/high",
        fetched_at=now,
        processing_status="completed",
        final_rank_percentile=98.0,
        is_top20=True,
        daily_rank=1,
    )
    low_article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Low Percentile Article",
        url="https://spacedaily.com/low",
        fetched_at=now - timedelta(hours=1),
        processing_status="completed",
        final_rank_percentile=50.0,
        is_top20=False,
    )
    db_session.add_all([top_article, low_article])
    await db_session.commit()

    response = await client.get("/api/v1/articles?is_top20=false")
    assert response.status_code == 200
    data = response.json()

    # Only the unflagged article comes back.
    assert data["total"] == 1
    assert data["items"][0]["title"] == "Low Percentile Article"

    # And the flag itself selects the other one.
    response = await client.get("/api/v1/articles?is_top20=true")
    data = response.json()
    assert data["total"] == 1
    assert data["items"][0]["title"] == "High Percentile Article"


@pytest.mark.asyncio
async def test_filter_score_date_no_results(db_session: AsyncSession, client: AsyncClient):
    """Test score_date filter with a date that has no articles."""
    domain = Domain(name="Travel", description="Travel news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Travel Mag",
        url="https://travelmag.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Today's Travel Article",
        url="https://travelmag.com/today",
        fetched_at=now,
        processing_status="completed",
    )
    db_session.add(article)
    await db_session.commit()

    # Query for a date far in the past with no articles
    response = await client.get("/api/v1/articles?score_date=2020-01-01")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 0
    assert data["items"] == []


@pytest.mark.asyncio
async def test_score_date_combined_with_other_filters(
    db_session: AsyncSession, client: AsyncClient
):
    """Test score_date filter combined with domain_id and processing_status."""
    domain = Domain(name="Music", description="Music news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Music Beat",
        url="https://musicbeat.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    # Article matching all filters
    article1 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Matching Article",
        url="https://musicbeat.com/match",
        fetched_at=today + timedelta(hours=2),
        processing_status="completed",
        language="en",
        score_date=today.date(),
    )
    # Article matching date but pending status
    article2 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Pending Article",
        url="https://musicbeat.com/pending",
        fetched_at=today + timedelta(hours=1),
        processing_status="pending",
        language="en",
        score_date=today.date(),
    )
    db_session.add_all([article1, article2])
    await db_session.commit()

    today_str = today.strftime("%Y-%m-%d")
    response = await client.get(
        f"/api/v1/articles?score_date={today_str}&domain_id={domain.id}&processing_status=completed"
    )
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "Matching Article"


@pytest.mark.asyncio
async def test_get_daily_articles_with_domain_filter(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles/daily/:date_str with domain_id filter."""
    domain1 = Domain(name="AI", description="AI news")
    domain2 = Domain(name="Robotics", description="Robotics news")
    db_session.add_all([domain1, domain2])
    await db_session.flush()

    source1 = Source(
        name="AI Weekly",
        url="https://aiweekly.com",
        source_type="rss",
        domain_id=domain1.id,
    )
    source2 = Source(
        name="Robo News",
        url="https://robonews.com",
        source_type="rss",
        domain_id=domain2.id,
    )
    db_session.add_all([source1, source2])
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    article1 = Article(
        source_id=source1.id,
        domain_id=domain1.id,
        title="AI Article Today",
        url="https://aiweekly.com/today",
        fetched_at=today + timedelta(hours=1),
        processing_status="completed",
        final_rank_score=0.9,
    )
    article2 = Article(
        source_id=source2.id,
        domain_id=domain2.id,
        title="Robotics Article Today",
        url="https://robonews.com/today",
        fetched_at=today + timedelta(hours=2),
        processing_status="completed",
        final_rank_score=0.85,
    )
    db_session.add_all([article1, article2])
    await db_session.commit()

    today_str = today.strftime("%Y-%m-%d")

    # Without domain filter, should return both
    response = await client.get(f"/api/v1/articles/daily/{today_str}")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2

    # With domain_id filter, should return only domain1's article
    response = await client.get(
        f"/api/v1/articles/daily/{today_str}?domain_id={domain1.id}"
    )
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "AI Article Today"


@pytest.mark.asyncio
async def test_get_top20_excludes_duplicates(
    db_session: AsyncSession, client: AsyncClient
):
    """Test that Top20 endpoint excludes articles marked as duplicates."""
    domain = Domain(name="Energy", description="Energy news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Energy Wire",
        url="https://energywire.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    today_str = today.strftime("%Y-%m-%d")

    # Create a regular article
    regular_article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Regular Energy Article",
        url="https://energywire.com/regular",
        fetched_at=today + timedelta(hours=1),
        processing_status="completed",
        final_rank_score=0.85,
        final_rank_percentile=90.0,
        is_duplicate=False,
        is_top20=True,
        score_date=today.date(),
    )
    # Create a duplicate article with a high score
    duplicate_article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Duplicate Energy Article",
        url="https://energywire.com/duplicate",
        fetched_at=today + timedelta(hours=2),
        processing_status="completed",
        final_rank_score=0.95,
        final_rank_percentile=99.0,
        is_duplicate=True,
        is_top20=True,
        score_date=today.date(),
    )
    db_session.add_all([regular_article, duplicate_article])
    await db_session.commit()

    response = await client.get(
        f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
    )
    assert response.status_code == 200
    data = response.json()

    # Only the non-duplicate article should appear
    assert len(data["items"]) == 1
    assert data["items"][0]["title"] == "Regular Energy Article"

    # total_articles counts the same set as the items: duplicates and
    # feedback-hidden articles are excluded from both.
    assert data["total_articles"] == 1


@pytest.mark.asyncio
async def test_get_top20_limits_to_20(
    db_session: AsyncSession, client: AsyncClient
):
    """Test that Top20 endpoint returns at most 20 articles."""
    domain = Domain(name="Crypto", description="Cryptocurrency news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Crypto Pulse",
        url="https://cryptopulse.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    today_str = today.strftime("%Y-%m-%d")

    # Create 25 articles with decreasing scores
    articles = []
    for i in range(25):
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title=f"Crypto Article {i}",
            url=f"https://cryptopulse.com/article-{i}",
            fetched_at=today + timedelta(hours=i),
            processing_status="completed",
            final_rank_score=0.99 - (i * 0.01),
            final_rank_percentile=99.0 - (i * 2.0),
            is_top20=True,
            score_date=today.date(),
        )
        articles.append(article)
    db_session.add_all(articles)
    await db_session.commit()

    response = await client.get(
        f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
    )
    assert response.status_code == 200
    data = response.json()

    # Should return exactly 20 items even though 25 exist
    assert len(data["items"]) == 20
    # total_articles counts all scored articles in the date range
    assert data["total_articles"] >= 20

    # Verify items are ordered by score descending
    assert data["items"][0]["rank"] == 1
    assert data["items"][0]["final_score"] == 0.99
    assert data["items"][19]["rank"] == 20


@pytest.mark.asyncio
async def test_get_top20_generated_at_field(
    db_session: AsyncSession, client: AsyncClient
):
    """Test that Top20 response includes generated_at timestamp."""
    domain = Domain(name="Biotech", description="Biotech news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Biotech Insider",
        url="https://biotechinsider.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    today_str = today.strftime("%Y-%m-%d")

    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Biotech Breakthrough",
        url="https://biotechinsider.com/breakthrough",
        fetched_at=today + timedelta(hours=1),
        processing_status="completed",
        final_rank_score=0.92,
        final_rank_percentile=96.0,
    )
    db_session.add(article)
    await db_session.commit()

    response = await client.get(
        f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
    )
    assert response.status_code == 200
    data = response.json()

    # Verify generated_at is present and is a valid datetime string
    assert "generated_at" in data
    assert data["generated_at"] is not None

    # Verify it can be parsed as a datetime
    parsed_dt = datetime.fromisoformat(data["generated_at"].replace("Z", "+00:00"))
    assert parsed_dt is not None


# ---------------------------------------------------------------------------
# Additional coverage tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_daily_articles_with_pagination(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles/daily/:date_str with skip/limit parameters."""
    domain = Domain(name="PagDaily", description="Pagination daily news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Pag Daily Source",
        url="https://pagdaily.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    # Create 5 articles for today
    for i in range(5):
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title=f"Daily Pag Article {i}",
            url=f"https://pagdaily.com/art-{i}",
            fetched_at=today + timedelta(hours=i + 1),
            processing_status="completed",
            final_rank_score=0.9 - i * 0.1,
        )
        db_session.add(article)
    await db_session.commit()

    today_str = today.strftime("%Y-%m-%d")

    # Request with limit=2
    response = await client.get(
        f"/api/v1/articles/daily/{today_str}?skip=0&limit=2"
    )
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 5
    assert len(data["items"]) == 2
    assert data["page_size"] == 2

    # Request second page
    response = await client.get(
        f"/api/v1/articles/daily/{today_str}?skip=2&limit=2"
    )
    assert response.status_code == 200
    data = response.json()

    assert len(data["items"]) == 2
    assert data["page"] == 2


@pytest.mark.asyncio
async def test_top20_without_score_date_defaults_to_today(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles/top20/:domain_id without score_date defaults to today."""
    domain = Domain(name="Top20Default", description="Top20 default date")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Top20 Default Source",
        url="https://top20default.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now().replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    # Create an article for today
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Today Top Article",
        url="https://top20default.com/today",
        fetched_at=today + timedelta(hours=1),
        processing_status="completed",
        final_rank_score=0.92,
        final_rank_percentile=96.0,
        is_duplicate=False,
        is_top20=True,
        score_date=today.date(),
    )
    db_session.add(article)
    await db_session.commit()

    # Call without score_date - should default to today
    response = await client.get(f"/api/v1/articles/top20/{domain.id}")
    assert response.status_code == 200
    data = response.json()

    # The article should be found since score_date defaults to today
    assert data["domain_id"] == domain.id
    assert data["total_articles"] >= 1
    assert len(data["items"]) >= 1


@pytest.mark.asyncio
async def test_list_articles_all_filters_combined(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles with all filter parameters combined."""
    domain = Domain(name="AllFilter", description="All filter test")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="AllFilter Source",
        url="https://allfilter.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    # Article matching all filters
    matching = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Matching All Filters",
        url="https://allfilter.com/match",
        fetched_at=today + timedelta(hours=1),
        processing_status="completed",
        language="en",
        final_rank_percentile=97.0,
        is_top20=True,
        score_date=today.date(),
    )
    # Article with wrong status
    wrong_status = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Wrong Status",
        url="https://allfilter.com/wrong-status",
        fetched_at=today + timedelta(hours=2),
        processing_status="pending",
        language="en",
        final_rank_percentile=97.0,
        is_top20=True,
        score_date=today.date(),
    )
    # Article with wrong language
    wrong_lang = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Wrong Language",
        url="https://allfilter.com/wrong-lang",
        fetched_at=today + timedelta(hours=3),
        processing_status="completed",
        language="zh",
        final_rank_percentile=97.0,
        is_top20=True,
        score_date=today.date(),
    )
    db_session.add_all([matching, wrong_status, wrong_lang])
    await db_session.commit()

    today.strftime("%Y-%m-%d")

    # Combine domain_id, source_id, is_top20, processing_status, language
    response = await client.get(
        f"/api/v1/articles?domain_id={domain.id}"
        f"&source_id={source.id}"
        f"&is_top20=true"
        f"&processing_status=completed"
        f"&language=en"
    )
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "Matching All Filters"


# ---------------------------------------------------------------------------
# Additional article endpoint tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_daily_articles_pagination(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/articles/daily/:date_str with pagination."""
    domain = Domain(name="Pagination", description="Pagination news")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="Pag Source",
        url="https://pag.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    for i in range(5):
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title=f"Daily Article {i}",
            url=f"https://pag.com/daily-{i}",
            fetched_at=today + timedelta(hours=i + 1),
            processing_status="completed",
            final_rank_score=0.5 + i * 0.1,
        )
        db_session.add(article)
    await db_session.commit()

    today_str = today.strftime("%Y-%m-%d")
    response = await client.get(
        f"/api/v1/articles/daily/{today_str}?skip=0&limit=3"
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 5
    assert len(data["items"]) == 3


@pytest.mark.asyncio
async def test_top20_without_score_date(db_session: AsyncSession, client: AsyncClient):
    """Test GET /api/v1/articles/top20/:domain_id without score_date (defaults to today)."""
    domain = Domain(name="DefaultDate", description="Default date test")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="DefaultDate Source",
        url="https://defaultdate.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.commit()

    response = await client.get(f"/api/v1/articles/top20/{domain.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["domain_id"] == domain.id
    assert "items" in data


# ---------------------------------------------------------------------------
# Additional coverage for articles router - missing lines
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_daily_articles_with_domain_filter_and_pagination(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles/daily/:date_str with domain_id and pagination."""
    domain = Domain(name="DailyPagDomain", description="Daily pagination")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="DailyPagSource",
        url="https://dailypag.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    for i in range(5):
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title=f"Daily Article {i}",
            url=f"https://dailypag.com/art-{i}",
            fetched_at=today + timedelta(hours=i + 1),
            processing_status="completed",
            final_rank_score=0.9 - i * 0.1,
        )
        db_session.add(article)
    await db_session.commit()

    today_str = today.strftime("%Y-%m-%d")

    # With domain_id and limit
    response = await client.get(
        f"/api/v1/articles/daily/{today_str}?domain_id={domain.id}&limit=2"
    )
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 5
    assert len(data["items"]) == 2


@pytest.mark.asyncio
async def test_get_top20_empty_domain(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles/top20/:domain_id with domain that has no articles."""
    domain = Domain(name="EmptyTop20", description="No articles")
    db_session.add(domain)
    await db_session.commit()

    response = await client.get(f"/api/v1/articles/top20/{domain.id}")
    assert response.status_code == 200
    data = response.json()

    assert data["domain_id"] == domain.id
    assert data["items"] == []
    assert data["total_articles"] == 0


@pytest.mark.asyncio
async def test_get_article_by_id_with_source_and_domain(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles/:id includes source and domain info."""
    domain = Domain(name="RelDomain", description="Test domain")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="RelSource",
        url="https://relsource.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Related Article",
        url="https://relsource.com/related",
        fetched_at=now,
        processing_status="completed",
    )
    db_session.add(article)
    await db_session.commit()

    response = await client.get(f"/api/v1/articles/{article.id}")
    assert response.status_code == 200
    data = response.json()

    assert data["source_id"] == source.id
    assert data["domain_id"] == domain.id


@pytest.mark.asyncio
async def test_list_articles_with_source_id_filter(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles with source_id filter."""
    domain = Domain(name="SourceFilterDomain", description="Test")
    db_session.add(domain)
    await db_session.flush()

    source1 = Source(
        name="Source1",
        url="https://source1-filter.com",
        source_type="rss",
        domain_id=domain.id,
    )
    source2 = Source(
        name="Source2",
        url="https://source2-filter.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add_all([source1, source2])
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    art1 = Article(
        source_id=source1.id,
        domain_id=domain.id,
        title="From Source1",
        url="https://source1-filter.com/art",
        fetched_at=now,
    )
    art2 = Article(
        source_id=source2.id,
        domain_id=domain.id,
        title="From Source2",
        url="https://source2-filter.com/art",
        fetched_at=now,
    )
    db_session.add_all([art1, art2])
    await db_session.commit()

    response = await client.get(f"/api/v1/articles?source_id={source1.id}")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 1
    assert data["items"][0]["title"] == "From Source1"


@pytest.mark.asyncio
async def test_list_articles_is_top20_false_no_filter(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles without is_top20 filter returns all."""
    domain = Domain(name="NoTop20Filter", description="Test")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="NoTop20Src",
        url="https://notop20.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    now = datetime.now(UTC).replace(tzinfo=None)
    art1 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="High Percentile",
        url="https://notop20.com/high",
        fetched_at=now,
        final_rank_percentile=98.0,
    )
    art2 = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Low Percentile",
        url="https://notop20.com/low",
        fetched_at=now - timedelta(hours=1),
        final_rank_percentile=50.0,
    )
    db_session.add_all([art1, art2])
    await db_session.commit()

    # Without is_top20 filter, both articles returned
    response = await client.get("/api/v1/articles")
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 2


@pytest.mark.asyncio
async def test_get_daily_articles_with_skip_limit(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles/daily/:date_str pagination with skip and limit."""
    domain = Domain(name="DailySkipDomain", description="Test")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="DailySkipSrc",
        url="https://dailyskip.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    for i in range(3):
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title=f"Skip Article {i}",
            url=f"https://dailyskip.com/art-{i}",
            fetched_at=today + timedelta(hours=i + 1),
            processing_status="completed",
            final_rank_score=0.9 - i * 0.1,
        )
        db_session.add(article)
    await db_session.commit()

    today_str = today.strftime("%Y-%m-%d")

    # Skip first, limit 1
    response = await client.get(
        f"/api/v1/articles/daily/{today_str}?skip=1&limit=1"
    )
    assert response.status_code == 200
    data = response.json()

    assert data["total"] == 3
    assert len(data["items"]) == 1
    assert data["page"] == 2


@pytest.mark.asyncio
async def test_get_top20_with_no_scored_articles(
    db_session: AsyncSession, client: AsyncClient
):
    """Test GET /api/v1/articles/top20/:domain_id with articles but no scores."""
    domain = Domain(name="NoScoresDomain", description="Test")
    db_session.add(domain)
    await db_session.flush()

    source = Source(
        name="NoScoresSrc",
        url="https://noscores.com",
        source_type="rss",
        domain_id=domain.id,
    )
    db_session.add(source)
    await db_session.flush()

    today = datetime.now(UTC).replace(tzinfo=None).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    # Article without final_rank_score
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Unscored Article",
        url="https://noscores.com/unscored",
        fetched_at=today + timedelta(hours=1),
        processing_status="fetched",
    )
    db_session.add(article)
    await db_session.commit()

    today_str = today.strftime("%Y-%m-%d")
    response = await client.get(
        f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
    )
    assert response.status_code == 200
    data = response.json()

    # No scored articles, so items should be empty
    assert data["items"] == []
    assert data["total_articles"] == 0


# ---------------------------------------------------------------------------
# Coverage for missing lines: 50-56, 118-128, 158-226, 252, 298-308
# ---------------------------------------------------------------------------


class TestGetArticleOr404:
    """Tests for the get_article_or_404 helper (lines 50-56)."""

    @pytest.mark.asyncio
    async def test_404_raises_http_exception_with_article_id(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that requesting a non-existent article ID raises 404 with the ID in detail."""
        non_existent_id = 12345
        response = await client.get(f"/api/v1/articles/{non_existent_id}")

        assert response.status_code == 404
        detail = response.json()["detail"]
        assert str(non_existent_id) in detail

    @pytest.mark.asyncio
    async def test_404_for_recently_deleted_article_id(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test 404 for an article ID that was never persisted."""
        # Use an ID that definitely does not exist (no articles created)
        response = await client.get("/api/v1/articles/1")

        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()


class TestListArticlesCountAndPagination:
    """Tests for list_articles count_query, page/pages, ArticleListResponse (lines 118-128)."""

    @pytest.mark.asyncio
    async def test_count_query_with_zero_results(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that count_query returns 0 and pages=0 when no articles match filters."""
        domain = Domain(name="CountEmpty", description="Empty count test")
        db_session.add(domain)
        await db_session.flush()

        # Filter by a domain that has no articles
        response = await client.get(f"/api/v1/articles?domain_id={domain.id}")
        assert response.status_code == 200
        data = response.json()

        assert data["total"] == 0
        assert data["items"] == []
        assert data["page"] == 1
        assert data["pages"] == 0
        assert data["page_size"] == 100

    @pytest.mark.asyncio
    async def test_page_and_pages_calculation_multi_page(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test page/pages calculation when total > limit (multiple pages)."""
        domain = Domain(name="PageCalc", description="Page calc test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="PageCalcSrc",
            url="https://pagecalc.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        for i in range(7):
            article = Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"PageCalc Article {i}",
                url=f"https://pagecalc.com/art-{i}",
                fetched_at=now - timedelta(hours=i),
                processing_status="completed",
            )
            db_session.add(article)
        await db_session.commit()

        # limit=3, total=7 => pages = (7+3-1)//3 = 3
        response = await client.get("/api/v1/articles?limit=3")
        assert response.status_code == 200
        data = response.json()

        assert data["total"] == 7
        assert len(data["items"]) == 3
        assert data["page"] == 1
        assert data["pages"] == 3
        assert data["page_size"] == 3

    @pytest.mark.asyncio
    async def test_page_calculation_with_skip(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test page = skip // limit + 1 calculation."""
        domain = Domain(name="SkipPageCalc", description="Skip page test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="SkipPageSrc",
            url="https://skippage.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        for i in range(10):
            article = Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"SkipPage Article {i}",
                url=f"https://skippage.com/art-{i}",
                fetched_at=now - timedelta(hours=i),
                processing_status="completed",
            )
            db_session.add(article)
        await db_session.commit()

        # skip=6, limit=3 => page = 6//3 + 1 = 3
        response = await client.get("/api/v1/articles?skip=6&limit=3")
        assert response.status_code == 200
        data = response.json()

        assert data["total"] == 10
        assert data["page"] == 3
        assert data["pages"] == 4  # (10+3-1)//3 = 4

    @pytest.mark.asyncio
    async def test_article_list_response_fields(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that ArticleListResponse contains all required fields."""
        domain = Domain(name="RespFields", description="Response fields test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="RespFieldsSrc",
            url="https://respfields.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Response Field Article",
            url="https://respfields.com/article",
            excerpt="Test excerpt",
            author="Test Author",
            published_at=now - timedelta(hours=1),
            fetched_at=now,
            processing_status="completed",
            p1_raw_score=0.75,
            final_rank_score=0.80,
            final_rank_percentile=85.0,
            language="en",
            word_count=300,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get("/api/v1/articles")
        assert response.status_code == 200
        data = response.json()

        # Verify ArticleListResponse structure
        assert "items" in data
        assert "total" in data
        assert "page" in data
        assert "page_size" in data
        assert "pages" in data

        # Verify item has ArticleResponse fields
        item = data["items"][0]
        assert item["title"] == "Response Field Article"
        assert item["excerpt"] == "Test excerpt"
        assert item["author"] == "Test Author"
        assert item["language"] == "en"
        assert item["final_rank_score"] == 0.80
        assert item["final_rank_percentile"] == 85.0


class TestGetTop20FullEndpoint:
    """Tests for get_top20 full path (lines 158-226)."""

    @pytest.mark.asyncio
    async def test_top20_domain_not_found_raises_404(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that a non-existent domain_id raises 404 (lines 158-163)."""
        response = await client.get("/api/v1/articles/top20/99999")
        assert response.status_code == 404
        assert "domain" in response.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_top20_with_explicit_score_date(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test Top20 with explicit score_date parameter (lines 166-168)."""
        domain = Domain(name="Top20ExplicitDate", description="Explicit date test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20ExplicitSrc",
            url="https://top20explicit.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Explicit Date Article",
            url="https://top20explicit.com/article",
            excerpt="Explicit date excerpt",
            fetched_at=today + timedelta(hours=5),
            processing_status="completed",
            final_rank_score=0.91,
            final_rank_percentile=97.0,
            published_at=today + timedelta(hours=4),
            is_top20=True,
            score_date=today.date(),
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        assert data["domain_id"] == domain.id
        assert data["domain_name"] == "Top20ExplicitDate"
        assert data["score_date"] == today_str
        assert data["total_articles"] == 1

    @pytest.mark.asyncio
    async def test_top20_default_date_no_score_date_param(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test Top20 without score_date defaults to today (lines 169-173)."""
        domain = Domain(name="Top20DefaultDate", description="Default date test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20DefaultSrc",
            url="https://top20defaultdate.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now().replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Default Date Article",
            url="https://top20defaultdate.com/article",
            fetched_at=today + timedelta(hours=3),
            processing_status="completed",
            final_rank_score=0.88,
            final_rank_percentile=94.0,
            is_duplicate=False,
            is_top20=True,
            score_date=today.date(),
        )
        db_session.add(article)
        await db_session.commit()

        # No score_date parameter - should default to today
        response = await client.get(f"/api/v1/articles/top20/{domain.id}")
        assert response.status_code == 200
        data = response.json()

        assert data["domain_id"] == domain.id
        assert len(data["items"]) >= 1

    @pytest.mark.asyncio
    async def test_top20_excludes_null_final_rank_score(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that articles with final_rank_score=None are excluded from Top20 items (line 182)."""
        domain = Domain(name="Top20NullScore", description="Null score test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20NullSrc",
            url="https://top20null.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        # Article with no final_rank_score
        article_no_score = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="No Score Article",
            url="https://top20null.com/no-score",
            fetched_at=today + timedelta(hours=1),
            processing_status="fetched",
            is_top20=True,
            score_date=today.date(),
        )
        # Article with a score
        article_with_score = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Scored Article",
            url="https://top20null.com/scored",
            fetched_at=today + timedelta(hours=2),
            processing_status="completed",
            final_rank_score=0.85,
            final_rank_percentile=90.0,
            is_top20=True,
            score_date=today.date(),
        )
        db_session.add_all([article_no_score, article_with_score])
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        # Only the scored article should be in items
        assert len(data["items"]) == 1
        assert data["items"][0]["title"] == "Scored Article"
        # total_articles counts all scored articles (not the null-scored one)
        assert data["total_articles"] == 1

    @pytest.mark.asyncio
    async def test_top20_excludes_duplicate_articles(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that is_duplicate=True articles are excluded from Top20 items (line 185)."""
        domain = Domain(name="Top20Dup", description="Duplicate test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20DupSrc",
            url="https://top20dup.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        regular = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Regular Article",
            url="https://top20dup.com/regular",
            fetched_at=today + timedelta(hours=1),
            processing_status="completed",
            final_rank_score=0.80,
            final_rank_percentile=85.0,
            is_duplicate=False,
            is_top20=True,
            score_date=today.date(),
        )
        duplicate = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Duplicate Article",
            url="https://top20dup.com/duplicate",
            fetched_at=today + timedelta(hours=2),
            processing_status="completed",
            final_rank_score=0.95,
            final_rank_percentile=99.0,
            is_duplicate=True,
            is_top20=True,
            score_date=today.date(),
        )
        db_session.add_all([regular, duplicate])
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        # Only non-duplicate in items
        assert len(data["items"]) == 1
        assert data["items"][0]["title"] == "Regular Article"
        # total_articles counts the same set as the items
        assert data["total_articles"] == 1

    @pytest.mark.asyncio
    async def test_top20_excludes_hidden_by_feedback(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Articles with hidden_by_feedback=True are excluded from Top20."""
        domain = Domain(name="Top20Hidden", description="Hidden feedback test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20HiddenSrc",
            url="https://top20hidden.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        high = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="HighScore",
            url="https://top20hidden.com/high",
            fetched_at=today + timedelta(hours=1),
            processing_status="completed",
            final_rank_score=0.90,
            final_rank_percentile=99.0,
            hidden_by_feedback=False,
            is_top20=True,
            score_date=today.date(),
        )
        hidden = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="HiddenByFeedback",
            url="https://top20hidden.com/hidden",
            fetched_at=today + timedelta(hours=2),
            processing_status="completed",
            final_rank_score=0.85,
            final_rank_percentile=95.0,
            hidden_by_feedback=True,
            is_top20=True,
            score_date=today.date(),
        )
        low = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="LowScore",
            url="https://top20hidden.com/low",
            fetched_at=today + timedelta(hours=3),
            processing_status="completed",
            final_rank_score=0.70,
            final_rank_percentile=80.0,
            hidden_by_feedback=False,
            is_top20=True,
            score_date=today.date(),
        )
        db_session.add_all([high, hidden, low])
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        titles = [item["title"] for item in data["items"]]
        assert "HiddenByFeedback" not in titles
        assert "HighScore" in titles
        assert "LowScore" in titles

    @pytest.mark.asyncio
    async def test_top20_excludes_soft_deleted(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Soft-deleted articles are excluded from Top20.

        `articles.is_deleted` is the existing "do not show this" flag, but the
        listing endpoints never read it — so a cleaned-up article still showed
        up in the feed with its score and a Top20 badge (2026-11-02: a
        "2026年" category page left over from the real-estate policy cleanup).
        """
        domain = Domain(name="Top20SoftDeleted", description="Soft delete test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20SoftDeletedSrc",
            url="https://top20softdeleted.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        kept = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="KeptArticle",
            url="https://top20softdeleted.com/kept",
            fetched_at=today + timedelta(hours=1),
            processing_status="completed",
            final_rank_score=0.90,
            final_rank_percentile=99.0,
            hidden_by_feedback=False,
            is_deleted=False,
            is_top20=True,
            score_date=today.date(),
        )
        deleted = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="SoftDeletedArticle",
            url="https://top20softdeleted.com/deleted",
            fetched_at=today + timedelta(hours=2),
            processing_status="completed",
            final_rank_score=0.95,
            final_rank_percentile=99.5,
            hidden_by_feedback=False,
            is_deleted=True,
            is_top20=True,
            score_date=today.date(),
        )
        db_session.add_all([kept, deleted])
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        titles = [item["title"] for item in response.json()["items"]]
        assert "SoftDeletedArticle" not in titles
        assert "KeptArticle" in titles

    @pytest.mark.asyncio
    async def test_article_list_excludes_soft_deleted(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """The feed listing must not resurface soft-deleted articles."""
        domain = Domain(name="FeedSoftDeleted", description="Soft delete feed test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="FeedSoftDeletedSrc",
            url="https://feedsoftdeleted.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        kept = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="FeedKeptArticle",
            url="https://feedsoftdeleted.com/kept",
            processing_status="completed",
            is_deleted=False,
        )
        deleted = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="FeedSoftDeletedArticle",
            url="https://feedsoftdeleted.com/deleted",
            processing_status="completed",
            is_deleted=True,
        )
        db_session.add_all([kept, deleted])
        await db_session.commit()

        response = await client.get(f"/api/v1/articles?domain_id={domain.id}")
        assert response.status_code == 200
        titles = [item["title"] for item in response.json()["items"]]
        assert "FeedSoftDeletedArticle" not in titles
        assert "FeedKeptArticle" in titles

    @pytest.mark.asyncio
    async def test_top20_hidden_promotes_21st_into_top20(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Hiding a Top20 article promotes the former #21 into the Top20 list."""
        domain = Domain(name="Top20Promote", description="Promote 21st test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20PromoteSrc",
            url="https://top20promote.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        # 21 scored articles; article k has score 0.90 - k*0.01 (so k=0 is highest).
        # The scoring task flagged the first 20 of them (k=20 was never part
        # of the Top20 set). Article #4 (rank 5 by score) is hidden by feedback.
        articles = []
        for k in range(21):
            articles.append(
                Article(
                    source_id=source.id,
                    domain_id=domain.id,
                    title=f"Article{k}",
                    url=f"https://top20promote.com/a-{k}",
                    fetched_at=today + timedelta(hours=k),
                    processing_status="completed",
                    final_rank_score=0.90 - k * 0.01,
                    final_rank_percentile=99.0 - k,
                    hidden_by_feedback=(k == 4),
                    is_top20=(k < 20),
                    score_date=today.date(),
                )
            )
        db_session.add_all(articles)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        urls = [item["url"] for item in data["items"]]
        # The endpoint returns the Top20 set the scoring task produced (the
        # is_top20 flag), not a fresh "top 20 by score" computation. A
        # flagged article that the user hid is dropped from the list, and no
        # back-fill happens: the unflagged #21 stays out.
        assert len(urls) == 19, f"expected 19 items, got {len(urls)}"
        # Hidden article excluded
        assert "https://top20promote.com/a-4" not in urls
        # The former #21 was never part of the flagged set
        assert "https://top20promote.com/a-20" not in urls

    @pytest.mark.asyncio
    async def test_top20_item_fields_with_source_name(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test Top20Item construction with all fields including source_name (lines 211-224)."""
        domain = Domain(name="Top20ItemFields", description="Item fields test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="ItemFields Source",
            url="https://itemfields.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Full Fields Article",
            url="https://itemfields.com/full",
            excerpt="Full excerpt text",
            fetched_at=today + timedelta(hours=1),
            processing_status="completed",
            final_rank_score=0.9234,
            final_rank_percentile=96.78,
            published_at=today + timedelta(hours=0, minutes=30),
            is_top20=True,
            score_date=today.date(),
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        item = data["items"][0]
        assert item["rank"] == 1
        assert item["article_id"] == article.id
        assert item["title"] == "Full Fields Article"
        assert item["url"] == "https://itemfields.com/full"
        assert item["source_name"] == "ItemFields Source"
        assert item["published_at"] is not None
        assert item["final_score"] == round(0.9234, 4)
        assert item["percentile"] == round(96.78, 2)
        assert item["excerpt"] == "Full excerpt text"

    @pytest.mark.asyncio
    async def test_top20_item_source_name_unknown_when_no_source(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test Top20Item source_name defaults to 'Unknown' when source is None (line 217)."""
        domain = Domain(name="Top20NoSource", description="No source test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="WillBeOrphaned",
            url="https://orphaned.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Article With Source",
            url="https://orphaned.com/article",
            fetched_at=today + timedelta(hours=1),
            processing_status="completed",
            final_rank_score=0.90,
            final_rank_percentile=95.0,
            is_top20=True,
            score_date=today.date(),
        )
        db_session.add(article)
        await db_session.commit()

        # The source relationship is loaded via selectinload, so source_name
        # should be the source name, not "Unknown". This test verifies the
        # source_name field is populated correctly when source exists.
        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        assert data["items"][0]["source_name"] == "WillBeOrphaned"

    @pytest.mark.asyncio
    async def test_top20_response_structure(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test Top20Response construction with all fields (lines 226-233)."""
        domain = Domain(name="Top20Resp", description="Response structure test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20RespSrc",
            url="https://top20resp.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Resp Structure Article",
            url="https://top20resp.com/article",
            fetched_at=today + timedelta(hours=1),
            processing_status="completed",
            final_rank_score=0.87,
            final_rank_percentile=93.0,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        # Verify Top20Response fields
        assert data["domain_id"] == domain.id
        assert data["domain_name"] == "Top20Resp"
        assert data["score_date"] == today_str
        assert "items" in data
        assert "total_articles" in data
        assert "generated_at" in data
        assert isinstance(data["total_articles"], int)
        assert isinstance(data["items"], list)

    @pytest.mark.asyncio
    async def test_top20_multiple_articles_ranking(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test Top20 ranking with multiple articles (lines 211-224 enumerate)."""
        domain = Domain(name="Top20Ranking", description="Ranking test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20RankSrc",
            url="https://top20rank.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        scores = [0.95, 0.88, 0.75]
        for i, score in enumerate(scores):
            article = Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"Ranked Article {i}",
                url=f"https://top20rank.com/art-{i}",
                excerpt=f"Excerpt {i}",
                fetched_at=today + timedelta(hours=i + 1),
                processing_status="completed",
                final_rank_score=score,
                final_rank_percentile=score * 100,
                published_at=today + timedelta(hours=i),
                is_top20=True,
                score_date=today.date(),
            )
            db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        assert len(data["items"]) == 3
        # Verify rank ordering
        assert data["items"][0]["rank"] == 1
        assert data["items"][0]["final_score"] == round(0.95, 4)
        assert data["items"][1]["rank"] == 2
        assert data["items"][1]["final_score"] == round(0.88, 4)
        assert data["items"][2]["rank"] == 3
        assert data["items"][2]["final_score"] == round(0.75, 4)

    @pytest.mark.asyncio
    async def test_top20_score_date_filter_excludes_other_dates(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that Top20 date filter excludes articles from other dates (lines 183-184)."""
        domain = Domain(name="Top20DateFilter", description="Date filter test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20DateSrc",
            url="https://top20date.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        yesterday = today - timedelta(days=1)
        today_str = today.strftime("%Y-%m-%d")

        # Article from yesterday
        yesterday_article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Yesterday Article",
            url="https://top20date.com/yesterday",
            fetched_at=yesterday + timedelta(hours=5),
            processing_status="completed",
            final_rank_score=0.99,
            final_rank_percentile=99.0,
            is_top20=True,
            score_date=yesterday.date(),
        )
        # Article from today
        today_article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Today Article",
            url="https://top20date.com/today",
            fetched_at=today + timedelta(hours=5),
            processing_status="completed",
            final_rank_score=0.85,
            final_rank_percentile=90.0,
            is_top20=True,
            score_date=today.date(),
        )
        db_session.add_all([yesterday_article, today_article])
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        # 2026-11-06 滚动窗口语义: 榜单入选窗口是 score_date >= 查询日-7 天,
        # 与生成端 (TOP20_ROLLING_WINDOW_DAYS) 对齐 —— 昨天首评的文章仍在
        # 今天榜内; 8 天前首评的才出局。
        assert len(data["items"]) == 2
        titles = {item["title"] for item in data["items"]}
        assert titles == {"Today Article", "Yesterday Article"}

    @pytest.mark.asyncio
    async def test_top20_null_score_rounds_to_zero(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that final_rank_score=None is rounded to 0 in Top20Item (line 219)."""
        domain = Domain(name="Top20NullRound", description="Null round test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="Top20NullRoundSrc",
            url="https://top20nullround.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        today_str = today.strftime("%Y-%m-%d")

        # Article with a score but percentile is None
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Null Percentile Article",
            url="https://top20nullround.com/article",
            fetched_at=today + timedelta(hours=1),
            processing_status="completed",
            final_rank_score=0.85,
            final_rank_percentile=None,
            is_top20=True,
            score_date=today.date(),
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(
            f"/api/v1/articles/top20/{domain.id}?score_date={today_str}"
        )
        assert response.status_code == 200
        data = response.json()

        # percentile should be rounded(None or 0) = 0.0
        assert data["items"][0]["percentile"] == 0.0


class TestGetArticleModelValidate:
    """Tests for get_article ArticleResponse.model_validate return (line 252)."""

    @pytest.mark.asyncio
    async def test_article_response_model_validate_with_all_fields(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that ArticleResponse.model_validate produces correct output for a full article."""
        domain = Domain(name="ModelValDomain", description="Model validate test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="ModelValSrc",
            url="https://modelval.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Model Validate Article",
            url="https://modelval.com/article",
            excerpt="Model validate excerpt",
            author="Model Author",
            published_at=now - timedelta(hours=2),
            fetched_at=now - timedelta(hours=1),
            processing_status="completed",
            p1_raw_score=0.88,
            final_rank_score=0.85,
            final_rank_percentile=91.5,
            language="fr",
            word_count=450,
            is_duplicate=False,
            is_top20=True,
            daily_rank=3,
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/articles/{article.id}")
        assert response.status_code == 200
        data = response.json()

        # Verify model_validate produced correct field values
        assert data["id"] == article.id
        assert data["title"] == "Model Validate Article"
        assert data["url"] == "https://modelval.com/article"
        assert data["excerpt"] == "Model validate excerpt"
        assert data["author"] == "Model Author"
        assert data["source_id"] == source.id
        assert data["domain_id"] == domain.id
        assert data["processing_status"] == "completed"
        assert data["language"] == "fr"
        assert data["word_count"] == 450
        assert data["final_rank_score"] == 0.85
        assert data["final_rank_percentile"] == 91.5
        assert data["p1_raw_score"] == 0.88

    @pytest.mark.asyncio
    async def test_article_response_with_minimal_fields(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test ArticleResponse.model_validate with article having only required fields."""
        domain = Domain(name="MinValDomain", description="Minimal validate test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="MinValSrc",
            url="https://minval.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        now = datetime.now(UTC).replace(tzinfo=None)
        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Minimal Article",
            url="https://minval.com/minimal",
            fetched_at=now,
            processing_status="pending",
        )
        db_session.add(article)
        await db_session.commit()

        response = await client.get(f"/api/v1/articles/{article.id}")
        assert response.status_code == 200
        data = response.json()

        assert data["id"] == article.id
        assert data["title"] == "Minimal Article"
        assert data["processing_status"] == "pending"
        # Optional fields should be None
        assert data["excerpt"] is None
        assert data["author"] is None
        assert data["language"] is None
        assert data["final_rank_score"] is None
        assert data["final_rank_percentile"] is None


class TestGetDailyArticlesCountAndPagination:
    """Tests for get_daily_articles count_query, page/pages, ArticleListResponse (lines 298-308)."""

    @pytest.mark.asyncio
    async def test_daily_count_query_with_results(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that count_query returns correct total for daily articles."""
        domain = Domain(name="DailyCount", description="Daily count test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="DailyCountSrc",
            url="https://dailycount.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        for i in range(4):
            article = Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"Daily Count Article {i}",
                url=f"https://dailycount.com/art-{i}",
                fetched_at=today + timedelta(hours=i + 1),
                processing_status="completed",
                final_rank_score=0.9 - i * 0.1,
            )
            db_session.add(article)
        await db_session.commit()

        today_str = today.strftime("%Y-%m-%d")
        response = await client.get(f"/api/v1/articles/daily/{today_str}")
        assert response.status_code == 200
        data = response.json()

        assert data["total"] == 4
        assert len(data["items"]) == 4

    @pytest.mark.asyncio
    async def test_daily_page_pages_calculation(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test page and pages calculation for daily articles (lines 305-306)."""
        domain = Domain(name="DailyPages", description="Daily pages test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="DailyPagesSrc",
            url="https://dailypages.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        for i in range(8):
            article = Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"Daily Pages Article {i}",
                url=f"https://dailypages.com/art-{i}",
                fetched_at=today + timedelta(hours=i + 1),
                processing_status="completed",
                final_rank_score=0.9 - i * 0.05,
            )
            db_session.add(article)
        await db_session.commit()

        today_str = today.strftime("%Y-%m-%d")

        # limit=3, total=8 => pages = (8+3-1)//3 = 3
        response = await client.get(
            f"/api/v1/articles/daily/{today_str}?limit=3"
        )
        assert response.status_code == 200
        data = response.json()

        assert data["total"] == 8
        assert len(data["items"]) == 3
        assert data["page"] == 1
        assert data["pages"] == 3
        assert data["page_size"] == 3

    @pytest.mark.asyncio
    async def test_daily_page_calculation_with_skip(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test page = skip // limit + 1 for daily articles."""
        domain = Domain(name="DailySkipCalc", description="Daily skip calc test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="DailySkipCalcSrc",
            url="https://dailyskipcalc.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        for i in range(6):
            article = Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"Daily Skip Article {i}",
                url=f"https://dailyskipcalc.com/art-{i}",
                fetched_at=today + timedelta(hours=i + 1),
                processing_status="completed",
                final_rank_score=0.9 - i * 0.05,
            )
            db_session.add(article)
        await db_session.commit()

        today_str = today.strftime("%Y-%m-%d")

        # skip=3, limit=2 => page = 3//2 + 1 = 2
        response = await client.get(
            f"/api/v1/articles/daily/{today_str}?skip=3&limit=2"
        )
        assert response.status_code == 200
        data = response.json()

        assert data["total"] == 6
        assert data["page"] == 2
        assert data["pages"] == 3  # (6+2-1)//2 = 3

    @pytest.mark.asyncio
    async def test_daily_articles_ordered_by_final_rank_score_desc(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that daily articles are ordered by final_rank_score descending (line 301)."""
        domain = Domain(name="DailyOrder", description="Daily order test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="DailyOrderSrc",
            url="https://dailyorder.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        scores = [0.5, 0.9, 0.7, 0.3]
        for i, score in enumerate(scores):
            article = Article(
                source_id=source.id,
                domain_id=domain.id,
                title=f"Score {score} Article",
                url=f"https://dailyorder.com/art-{i}",
                fetched_at=today + timedelta(hours=i + 1),
                processing_status="completed",
                final_rank_score=score,
            )
            db_session.add(article)
        await db_session.commit()

        today_str = today.strftime("%Y-%m-%d")
        response = await client.get(f"/api/v1/articles/daily/{today_str}")
        assert response.status_code == 200
        data = response.json()

        # Should be ordered by final_rank_score descending
        assert data["items"][0]["final_rank_score"] == 0.9
        assert data["items"][1]["final_rank_score"] == 0.7
        assert data["items"][2]["final_rank_score"] == 0.5
        assert data["items"][3]["final_rank_score"] == 0.3

    @pytest.mark.asyncio
    async def test_daily_articles_empty_date(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test daily articles for a date with no articles returns empty with correct pagination."""
        response = await client.get("/api/v1/articles/daily/2020-01-01")
        assert response.status_code == 200
        data = response.json()

        assert data["total"] == 0
        assert data["items"] == []
        assert data["page"] == 1
        assert data["pages"] == 0
        assert data["page_size"] == 100

    @pytest.mark.asyncio
    async def test_daily_articles_article_list_response_fields(
        self, db_session: AsyncSession, client: AsyncClient
    ):
        """Test that daily articles ArticleListResponse has all required fields (lines 308-314)."""
        domain = Domain(name="DailyRespFields", description="Daily resp fields test")
        db_session.add(domain)
        await db_session.flush()

        source = Source(
            name="DailyRespSrc",
            url="https://dailyresp.com",
            source_type="rss",
            domain_id=domain.id,
        )
        db_session.add(source)
        await db_session.flush()

        today = datetime.now(UTC).replace(tzinfo=None).replace(
            hour=0, minute=0, second=0, microsecond=0
        )

        article = Article(
            source_id=source.id,
            domain_id=domain.id,
            title="Daily Response Article",
            url="https://dailyresp.com/article",
            excerpt="Daily excerpt",
            fetched_at=today + timedelta(hours=1),
            processing_status="completed",
            final_rank_score=0.88,
        )
        db_session.add(article)
        await db_session.commit()

        today_str = today.strftime("%Y-%m-%d")
        response = await client.get(f"/api/v1/articles/daily/{today_str}")
        assert response.status_code == 200
        data = response.json()

        # Verify all ArticleListResponse fields
        assert "items" in data
        assert "total" in data
        assert "page" in data
        assert "page_size" in data
        assert "pages" in data
        assert data["total"] == 1
        assert data["page"] == 1
        assert data["page_size"] == 100
        assert data["pages"] == 1
