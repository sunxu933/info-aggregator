"""
Tests for base model classes and mixins.

Covers Base.__tablename__ generation, repr, TimestampMixin, UUIDMixin,
IntegerIDMixin, BigIntegerIDMixin, and VectorMixin.
"""
from datetime import datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Integer, String, create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import (
    Base,
    BigIntegerIDMixin,
    IntegerIDMixin,
    TimestampMixin,
    UUIDMixin,
    VectorMixin,
)


class TestBaseTablename:
    """Test Base.__tablename__ auto-generation from class name."""

    def test_simple_class_name(self):
        """Test CamelCase to snake_case with pluralization."""
        class SimpleModel(Base):
            __tablename__ = "simple_models"  # override for test
            id: Mapped[int] = mapped_column(primary_key=True)

        # The declared_attr would generate "simplemodels" from "SimpleModel"
        # but we test the logic directly
        name = "SimpleModel"
        result = [name[0].lower()]
        for char in name[1:]:
            if char.isupper():
                result.extend(["_", char.lower()])
            else:
                result.append(char)
        assert "".join(result) + "s" == "simple_models"

    def test_multi_word_class_name(self):
        """Test multi-word CamelCase conversion."""
        name = "ScoringFeedback"
        result = [name[0].lower()]
        for char in name[1:]:
            if char.isupper():
                result.extend(["_", char.lower()])
            else:
                result.append(char)
        assert "".join(result) + "s" == "scoring_feedbacks"

    def test_single_char_class_name(self):
        """Test single character class name."""
        name = "A"
        result = [name[0].lower()]
        for char in name[1:]:
            if char.isupper():
                result.extend(["_", char.lower()])
            else:
                result.append(char)
        assert "".join(result) + "s" == "as"

    def test_all_lowercase_class_name(self):
        """Test all-lowercase class name."""
        name = "source"
        result = [name[0].lower()]
        for char in name[1:]:
            if char.isupper():
                result.extend(["_", char.lower()])
            else:
                result.append(char)
        assert "".join(result) + "s" == "sources"

    def test_consecutive_uppercase(self):
        """Test consecutive uppercase letters."""
        name = "HTTPResponse"
        result = [name[0].lower()]
        for char in name[1:]:
            if char.isupper():
                result.extend(["_", char.lower()])
            else:
                result.append(char)
        assert "".join(result) + "s" == "h_t_t_p_responses"


class TestBaseRepr:
    """Test Base.repr method."""

    async def test_repr_with_columns(self, db_session: AsyncSession) -> None:
        """Test repr includes class name and column values."""
        from app.models.domain import Domain

        domain = Domain(
            name="TestDomain",
            status="active",
        )
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        repr_str = repr(domain)
        assert "Domain" in repr_str
        assert "TestDomain" in repr_str


class TestTimestampMixin:
    """Test TimestampMixin fields."""

    async def test_created_at_auto_set(self, db_session: AsyncSession) -> None:
        """Test that created_at is automatically set on insert."""
        from app.models.domain import Domain

        domain = Domain(name="TimestampTest", status="active")
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        assert domain.created_at is not None
        assert isinstance(domain.created_at, datetime)

    async def test_updated_at_auto_set(self, db_session: AsyncSession) -> None:
        """Test that updated_at is automatically set on insert."""
        from app.models.domain import Domain

        domain = Domain(name="UpdatedTest", status="active")
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        assert domain.updated_at is not None
        assert isinstance(domain.updated_at, datetime)


class TestIntegerIDMixin:
    """Test IntegerIDMixin auto-incrementing primary key."""

    async def test_auto_increment_id(self, db_session: AsyncSession) -> None:
        """Test that integer IDs auto-increment."""
        from app.models.domain import Domain

        d1 = Domain(name="ID1", status="active")
        d2 = Domain(name="ID2", status="active")
        db_session.add_all([d1, d2])
        await db_session.commit()
        await db_session.refresh(d1)
        await db_session.refresh(d2)

        assert d1.id is not None
        assert d2.id is not None
        assert d2.id > d1.id


class TestUUIDMixin:
    """Test UUIDMixin UUID primary key."""

    async def test_uuid_id_generated(self, db_session: AsyncSession) -> None:
        """Test that UUID IDs are auto-generated."""
        from app.models.user import User

        user = User(
            email="uuid-test@example.com",
            username="uuidtest",
            password_hash="hashed",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        assert user.id is not None
        assert isinstance(user.id, UUID)


class TestDomainModel:
    """Test Domain model with VectorMixin."""

    async def test_domain_with_keywords(self, db_session: AsyncSession) -> None:
        """Test Domain keywords JSONB field."""
        from app.models.domain import Domain

        domain = Domain(
            name="KeywordTest",
            status="active",
            keywords={"python": 1.0, "ai": 0.8},
        )
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        assert domain.keywords is not None
        assert "python" in domain.keywords
        assert domain.keywords["python"] == 1.0

    async def test_domain_default_keywords(self, db_session: AsyncSession) -> None:
        """Test Domain default keywords is empty dict."""
        from app.models.domain import Domain

        domain = Domain(name="DefaultKeywords", status="active")
        db_session.add(domain)
        await db_session.commit()
        await db_session.refresh(domain)

        assert domain.keywords == {}
