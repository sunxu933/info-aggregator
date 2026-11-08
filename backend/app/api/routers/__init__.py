"""API routers initialization and aggregation."""

from fastapi import APIRouter

# Create main API router
api_router = APIRouter()

# Import and include sub-routers
from app.api.routers import (
    admin,
    analytics,
    articles,
    auth,
    content,
    domains,
    feedback,
    interests,
    mp,
    monitor,
    policy,
    quality,
    source_discovery,
    source_management,
    sources,
    tasks,
)

# Include routers — each router declares its own prefix (e.g. prefix="/domains"),
# so we do NOT add a duplicate outer prefix here.
api_router.include_router(auth.router)
api_router.include_router(domains.router, tags=["domains"])
api_router.include_router(sources.router, tags=["sources"])
api_router.include_router(articles.router, tags=["articles"])
api_router.include_router(tasks.router, tags=["tasks"])
api_router.include_router(feedback.router, tags=["feedback"])
api_router.include_router(interests.router, tags=["interests"])
api_router.include_router(mp.router, tags=["mini-program"])
api_router.include_router(analytics.router, tags=["analytics"])
api_router.include_router(quality.router)
api_router.include_router(admin.router, tags=["admin"])
api_router.include_router(source_discovery.router, prefix="/source-discovery", tags=["source-discovery"])
api_router.include_router(source_management.router, tags=["source-management"])
api_router.include_router(content.router, tags=["content"])
api_router.include_router(policy.router, tags=["policy"])
api_router.include_router(monitor.router, tags=["monitor"])
