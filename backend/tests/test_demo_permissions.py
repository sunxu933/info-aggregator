"""Read-only viewer permissions and article-visibility regressions."""

from datetime import UTC, date, datetime

import pytest

from app.core.security import create_access_token
from app.models.article import Article
from app.models.domain import Domain
from app.models.source import Source
from app.models.user import User


async def _seed(db_session):
    owner = User(username="owner", email="owner@example.com", password_hash="x", role="admin")
    viewer = User(username="viewer", email="viewer@example.com", password_hash="x", role="demo")
    db_session.add_all([owner, viewer])
    await db_session.flush()
    domain = Domain(user_id=owner.id, name="OwnerDomain", semantic_config={})
    db_session.add(domain)
    await db_session.flush()
    source = Source(user_id=owner.id, domain_id=domain.id, name="OwnerSource", url="https://example.com/source")
    db_session.add(source)
    await db_session.flush()
    article = Article(
        source_id=source.id,
        domain_id=domain.id,
        title="Shared article",
        url="https://example.com/article",
        final_rank_score=0.9,
        final_rank_percentile=99,
        is_top20=True,
        score_date=date.today(),
        doc_fields_extracted_at=datetime.now(UTC),
        doc_type="通知",
    )
    db_session.add(article)
    await db_session.commit()
    return owner, viewer, domain, source, article


def _headers(user):
    return {"Authorization": f"Bearer {create_access_token(str(user.id))}"}


@pytest.mark.asyncio
async def test_demo_write_and_paid_operations_are_forbidden(auth_client, db_session):
    _, viewer, domain, source, article = await _seed(db_session)
    headers = _headers(viewer)
    requests = [
        ("POST", "/api/v1/feedback/", {"article_id": article.id, "relevance_score": 1, "quality_score": 1}),
        ("POST", f"/api/v1/mp/article/{article.id}/translate", {}),
        ("POST", "/api/v1/interests/accept", {"name": "ViewerDomain"}),
        ("POST", "/api/v1/interests/track", {"signal_type": "search", "detail": {"query": "secret"}}),
        ("GET", "/api/v1/interests/recommendations", None),
        ("POST", "/api/v1/domains/", {"name": "ViewerDomain", "keywords": {}}),
        ("POST", "/api/v1/domains/suggest-keywords", {"name": "ViewerDomain"}),
        ("PUT", f"/api/v1/domains/{domain.id}", {"name": "Changed"}),
        ("DELETE", f"/api/v1/domains/{domain.id}", None),
        ("POST", f"/api/v1/domains/{domain.id}/discover", {}),
        ("POST", f"/api/v1/domains/{domain.id}/fetch", {}),
        ("POST", "/api/v1/sources/", {"domain_id": domain.id, "name": "NewSource", "url": "https://example.com/new"}),
        ("PUT", f"/api/v1/sources/{source.id}", {"name": "Changed"}),
        ("DELETE", f"/api/v1/sources/{source.id}", None),
        ("POST", f"/api/v1/sources/{source.id}/fetch", {}),
        ("POST", f"/api/v1/sources/{source.id}/evaluate", {}),
        ("POST", "/api/v1/tasks/trigger/discovery?domain_id=" + str(domain.id), {}),
        ("POST", "/api/v1/tasks/trigger/fetch?domain_id=" + str(domain.id), {}),
        ("POST", "/api/v1/tasks/trigger/scoring?domain_id=" + str(domain.id), {}),
    ]
    for method, path, payload in requests:
        response = await auth_client.request(method, path, headers=headers, json=payload)
        assert response.status_code == 403, (method, path, response.text)
    await db_session.refresh(article)
    assert article.hidden_by_feedback is False
    assert article.content_zh is None


@pytest.mark.asyncio
async def test_demo_can_read_configuration_but_not_owner_articles(auth_client, db_session):
    _, viewer, domain, source, article = await _seed(db_session)
    headers = _headers(viewer)
    top20 = await auth_client.get("/api/v1/articles/top20", headers=headers)
    assert top20.status_code == 200
    assert top20.json()["items"] == []

    feed = await auth_client.get("/api/v1/content/items", headers=headers)
    assert feed.status_code == 200
    assert feed.json()["items"] == []
    assert feed.json()["total"] == 0

    search = await auth_client.get("/api/v1/content/search?q=Shared", headers=headers)
    assert search.status_code == 200
    assert search.json()["items"] == []

    policies = await auth_client.get("/api/v1/policy/documents", headers=headers)
    assert policies.status_code == 200
    assert policies.json()["items"] == []

    for path in (f"/api/v1/content/items/{article.id}", f"/api/v1/articles/{article.id}"):
        detail = await auth_client.get(path, headers=headers)
        assert detail.status_code == 404, path

    assert (await auth_client.get(f"/api/v1/domains/{domain.id}", headers=headers)).status_code == 200
    assert (await auth_client.get(f"/api/v1/sources/{source.id}", headers=headers)).status_code == 200


@pytest.mark.asyncio
async def test_policy_excludes_low_quality_articles(auth_client, db_session):
    owner, _, _, _, article = await _seed(db_session)
    article.is_low_quality = True
    await db_session.commit()
    response = await auth_client.get("/api/v1/policy/documents", headers=_headers(owner))
    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["total"] == 0


@pytest.mark.asyncio
async def test_positive_feedback_restores_hidden_article(auth_client, db_session):
    owner, _, _, _, article = await _seed(db_session)
    article.hidden_by_feedback = True
    article.is_top20 = False
    article.daily_rank = 3
    await db_session.commit()
    response = await auth_client.post(
        "/api/v1/feedback/",
        headers=_headers(owner),
        json={"article_id": article.id, "relevance_score": 5, "quality_score": 5},
    )
    assert response.status_code == 201
    await db_session.refresh(article)
    assert article.hidden_by_feedback is False
    assert article.is_top20 is False
