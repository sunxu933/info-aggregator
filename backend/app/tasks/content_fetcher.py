"""
Celery tasks for content fetching.

These tasks run in the background to fetch content from registered sources.
"""

from app.tasks.celery_app import celery_app


@celery_app.task(name="app.tasks.content_fetcher.fetch_from_sources")
def fetch_from_sources() -> dict:
    """
    Fetch content from all active sources.

    Returns:
        Dictionary with fetch results
    """
    # TODO: Implement content fetching logic
    return {"status": "success", "items_fetched": 0}
