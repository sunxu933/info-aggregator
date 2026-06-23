"""
Tests for common Pydantic schemas.

Covers TimestampSchema, UUIDSchema, PaginationParams, PaginatedResponse,
MessageResponse, and ErrorResponse.
"""
from datetime import datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.common import (
    ErrorResponse,
    MessageResponse,
    PaginatedResponse,
    PaginationParams,
    TimestampSchema,
    UUIDSchema,
)


class TestTimestampSchema:
    """Test TimestampSchema."""

    def test_valid_timestamps(self):
        """Test creating schema with valid timestamps."""
        now = datetime.now()
        schema = TimestampSchema(created_at=now, updated_at=now)

        assert schema.created_at == now
        assert schema.updated_at == now

    def test_from_attributes(self):
        """Test from_attributes config allows ORM model conversion."""

        class FakeORM:
            created_at = datetime(2024, 1, 1)
            updated_at = datetime(2024, 6, 1)

        schema = TimestampSchema.model_validate(FakeORM(), from_attributes=True)
        assert schema.created_at == datetime(2024, 1, 1)

    def test_missing_fields_raise_error(self):
        """Test that missing required fields raise ValidationError."""
        with pytest.raises(ValidationError):
            TimestampSchema()


class TestUUIDSchema:
    """Test UUIDSchema."""

    def test_valid_uuid(self):
        """Test creating schema with valid UUID."""
        uid = uuid4()
        schema = UUIDSchema(id=uid)

        assert schema.id == uid

    def test_from_attributes(self):
        """Test from_attributes config allows ORM model conversion."""

        class FakeORM:
            id = uuid4()

        schema = UUIDSchema.model_validate(FakeORM(), from_attributes=True)
        assert schema.id == FakeORM.id

    def test_missing_id_raises_error(self):
        """Test that missing id raises ValidationError."""
        with pytest.raises(ValidationError):
            UUIDSchema()


class TestPaginationParams:
    """Test PaginationParams."""

    def test_default_values(self):
        """Test default pagination values."""
        params = PaginationParams()

        assert params.page == 1
        assert params.page_size == 20

    def test_custom_values(self):
        """Test custom pagination values."""
        params = PaginationParams(page=3, page_size=50)

        assert params.page == 3
        assert params.page_size == 50

    def test_offset_calculation(self):
        """Test offset property calculation."""
        params = PaginationParams(page=1, page_size=20)
        assert params.offset == 0

        params = PaginationParams(page=3, page_size=10)
        assert params.offset == 20

        params = PaginationParams(page=5, page_size=25)
        assert params.offset == 100

    def test_limit_property(self):
        """Test limit property equals page_size."""
        params = PaginationParams(page_size=30)
        assert params.limit == 30

    def test_page_minimum(self):
        """Test page must be >= 1."""
        with pytest.raises(ValidationError):
            PaginationParams(page=0)

    def test_page_size_minimum(self):
        """Test page_size must be >= 1."""
        with pytest.raises(ValidationError):
            PaginationParams(page_size=0)

    def test_page_size_maximum(self):
        """Test page_size must be <= 100."""
        with pytest.raises(ValidationError):
            PaginationParams(page_size=101)

    def test_page_size_boundary_100(self):
        """Test page_size of 100 is valid."""
        params = PaginationParams(page_size=100)
        assert params.page_size == 100

    def test_page_size_boundary_1(self):
        """Test page_size of 1 is valid."""
        params = PaginationParams(page_size=1)
        assert params.page_size == 1


class TestPaginatedResponse:
    """Test PaginatedResponse."""

    def test_create_method(self):
        """Test create factory method."""
        response = PaginatedResponse.create(
            items=["a", "b", "c"],
            total=10,
            page=1,
            page_size=5,
        )

        assert response.items == ["a", "b", "c"]
        assert response.total == 10
        assert response.page == 1
        assert response.page_size == 5
        assert response.pages == 2  # (10 + 5 - 1) // 5 = 2

    def test_create_exact_pages(self):
        """Test create with total exactly divisible by page_size."""
        response = PaginatedResponse.create(
            items=["a"] * 10,
            total=20,
            page=1,
            page_size=10,
        )

        assert response.pages == 2

    def test_create_single_page(self):
        """Test create with all items on one page."""
        response = PaginatedResponse.create(
            items=["a", "b"],
            total=2,
            page=1,
            page_size=10,
        )

        assert response.pages == 1

    def test_create_empty_items(self):
        """Test create with empty items list."""
        response = PaginatedResponse.create(
            items=[],
            total=0,
            page=1,
            page_size=10,
        )

        assert response.items == []
        assert response.total == 0
        assert response.pages == 0

    def test_create_pages_calculation_remainder(self):
        """Test pages calculation with remainder."""
        # 23 items, 10 per page = 3 pages
        response = PaginatedResponse.create(
            items=[],
            total=23,
            page=1,
            page_size=10,
        )

        assert response.pages == 3

    def test_direct_construction(self):
        """Test direct construction of PaginatedResponse."""
        response = PaginatedResponse(
            items=["x"],
            total=1,
            page=1,
            page_size=10,
            pages=1,
        )

        assert response.items == ["x"]
        assert response.total == 1


class TestMessageResponse:
    """Test MessageResponse."""

    def test_with_message(self):
        """Test creating response with message."""
        response = MessageResponse(message="Operation successful")

        assert response.message == "Operation successful"
        assert response.success is True

    def test_with_success_false(self):
        """Test creating response with success=False."""
        response = MessageResponse(message="Operation failed", success=False)

        assert response.message == "Operation failed"
        assert response.success is False

    def test_default_success(self):
        """Test default success value is True."""
        response = MessageResponse(message="test")
        assert response.success is True


class TestErrorResponse:
    """Test ErrorResponse."""

    def test_with_required_fields(self):
        """Test creating error response with required fields."""
        response = ErrorResponse(
            error="NotFound",
            message="Resource not found",
        )

        assert response.error == "NotFound"
        assert response.message == "Resource not found"
        assert response.detail is None

    def test_with_detail(self):
        """Test creating error response with detail."""
        response = ErrorResponse(
            error="ValidationError",
            message="Invalid input",
            detail="Field 'email' must be a valid email address",
        )

        assert response.detail == "Field 'email' must be a valid email address"

    def test_missing_required_fields(self):
        """Test that missing required fields raise ValidationError."""
        with pytest.raises(ValidationError):
            ErrorResponse()

        with pytest.raises(ValidationError):
            ErrorResponse(error="SomeError")

        with pytest.raises(ValidationError):
            ErrorResponse(message="Some message")
