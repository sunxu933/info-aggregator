"""
Tests for app.tasks.source_discovery module.

Covers the discover_new_sources Celery task stub.
"""

from unittest.mock import patch

import pytest

from app.tasks.source_discovery import discover_new_sources


@pytest.mark.unit
class TestDiscoverNewSources:
    """Tests for the discover_new_sources Celery task stub."""

    def test_returns_success_dict(self) -> None:
        """Test task returns success status dictionary."""
        result = discover_new_sources()

        assert isinstance(result, dict)
        assert result["status"] == "success"

    def test_returns_sources_found_zero(self) -> None:
        """Test task returns zero sources found (stub implementation)."""
        result = discover_new_sources()

        assert result["sources_found"] == 0

    def test_result_has_expected_keys(self) -> None:
        """Test result dict has expected keys."""
        result = discover_new_sources()

        assert "status" in result
        assert "sources_found" in result

    def test_task_is_registered(self) -> None:
        """Test task has the expected name registered with Celery."""
        assert discover_new_sources.name == "app.tasks.source_discovery.discover_new_sources"

    def test_task_is_callable(self) -> None:
        """Test task is directly callable."""
        assert callable(discover_new_sources)

    def test_task_returns_consistent_results(self) -> None:
        """Test task returns consistent results on multiple calls."""
        result1 = discover_new_sources()
        result2 = discover_new_sources()

        assert result1 == result2
