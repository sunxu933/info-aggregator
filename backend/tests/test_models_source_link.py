"""Tests for SourceLink model helper methods."""
from app.models.source_link import SourceLink


class TestSourceLinkHelpers:
    """Cover is_external_source_reference, is_self_reference, is_high_confidence."""

    def test_is_external_source_reference_true(self) -> None:
        """External reference: internal=False, target set, different source."""
        link = SourceLink(
            source_id=1,
            target_source_id=2,
            target_url="https://other.com",
            link_type="citation",
            is_internal=False,
            confidence=0.9,
        )
        assert link.is_external_source_reference() is True

    def test_is_external_source_reference_internal_link(self) -> None:
        """Internal link is not an external reference."""
        link = SourceLink(
            source_id=1,
            target_source_id=2,
            target_url="https://other.com",
            link_type="citation",
            is_internal=True,
            confidence=0.9,
        )
        assert link.is_external_source_reference() is False

    def test_is_external_source_reference_no_target(self) -> None:
        """No target_source_id is not an external reference."""
        link = SourceLink(
            source_id=1,
            target_source_id=None,
            target_url="https://other.com",
            link_type="citation",
            is_internal=False,
            confidence=0.9,
        )
        assert link.is_external_source_reference() is False

    def test_is_self_reference_true(self) -> None:
        """Link where source_id == target_source_id."""
        link = SourceLink(
            source_id=1,
            target_source_id=1,
            target_url="https://self.com",
            link_type="internal",
            is_internal=True,
            confidence=0.5,
        )
        assert link.is_self_reference() is True

    def test_is_self_reference_false(self) -> None:
        """Link where source_id != target_source_id."""
        link = SourceLink(
            source_id=1,
            target_source_id=2,
            target_url="https://other.com",
            link_type="citation",
            is_internal=False,
            confidence=0.5,
        )
        assert link.is_self_reference() is False

    def test_is_high_confidence_above_threshold(self) -> None:
        """Confidence above threshold."""
        link = SourceLink(
            source_id=1,
            target_source_id=2,
            target_url="https://other.com",
            link_type="citation",
            is_internal=False,
            confidence=0.85,
        )
        assert link.is_high_confidence(threshold=0.7) is True

    def test_is_high_confidence_below_threshold(self) -> None:
        """Confidence below threshold."""
        link = SourceLink(
            source_id=1,
            target_source_id=2,
            target_url="https://other.com",
            link_type="citation",
            is_internal=False,
            confidence=0.5,
        )
        assert link.is_high_confidence(threshold=0.7) is False
