"""
Tests for app.tasks.content_fetcher module.

Covers the fetch_from_sources Celery task stub.
"""

from unittest.mock import patch

import pytest

from app.tasks.content_fetcher import fetch_from_sources


@pytest.mark.unit
class TestFetchFromSources:
    """Tests for the fetch_from_sources Celery task stub."""

    def test_returns_success_dict(self) -> None:
        """Test task returns success status dictionary."""
        result = fetch_from_sources()

        assert isinstance(result, dict)
        assert result["status"] == "success"

    def test_returns_items_fetched_zero(self) -> None:
        """Test task returns zero items fetched (stub implementation)."""
        result = fetch_from_sources()

        assert result["items_fetched"] == 0

    def test_result_has_expected_keys(self) -> None:
        """Test result dict has expected keys."""
        result = fetch_from_sources()

        assert "status" in result
        assert "items_fetched" in result

    def test_task_is_registered(self) -> None:
        """Test task has the expected name registered with Celery."""
        assert fetch_from_sources.name == "app.tasks.content_fetcher.fetch_from_sources"

    def test_task_is_callable(self) -> None:
        """Test task is directly callable."""
        assert callable(fetch_from_sources)

    def test_task_returns_consistent_results(self) -> None:
        """Test task returns consistent results on multiple calls."""
        result1 = fetch_from_sources()
        result2 = fetch_from_sources()

        assert result1 == result2
