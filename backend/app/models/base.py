"""
Base SQLAlchemy models with common mixins.

Provides base classes and mixins used across all ORM models.
"""
from datetime import datetime
from uuid import UUID, uuid4

from pgvector.sqlalchemy import Vector
from sqlalchemy import DateTime, func
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, declared_attr, mapped_column


class Base(DeclarativeBase):
    """Base class for all ORM models."""

    # Codebase mixes legacy (non-Mapped[]) and Mapped[] annotations.
    # Allow unmapped annotations so models import under SQLAlchemy 2.0 strict mode.
    __allow_unmapped__ = True

    @declared_attr.directive
    def __tablename__(cls) -> str:
        """Generate table name from class name."""
        name = cls.__name__
        # Convert CamelCase to snake_case
        result = [name[0].lower()]
        for char in name[1:]:
            if char.isupper():
                result.extend(["_", char.lower()])
            else:
                result.append(char)
        return "".join(result) + "s"  # Pluralize

    def repr(self) -> str:
        """Generate string representation."""
        class_name = self.__class__.__name__
        attrs = {}
        for column in self.__table__.columns:
            attrs[column.name] = getattr(self, column.name)
        return f"{class_name}({attrs})"

    __repr__ = repr


class TimestampMixin:
    """
    Mixin that adds timestamp fields to a model.

    Attributes:
        created_at: Timestamp when the record was created
        updated_at: Timestamp when the record was last updated
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class UUIDMixin:
    """
    Mixin that adds a UUID primary key to a model.

    Attributes:
        id: UUID primary key
    """

    id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        primary_key=True,
        default=uuid4,
        nullable=False,
    )


class IntegerIDMixin:
    """
    Mixin that adds a serial integer primary key to a model.

    For models that prefer integer IDs over UUIDs.

    Attributes:
        id: Auto-incrementing integer primary key
    """

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
        nullable=False,
    )


class BigIntegerIDMixin:
    """
    Mixin that adds a big serial integer primary key to a model.

    For models with high volume that require BigInt IDs.

    Attributes:
        id: Auto-incrementing big integer primary key
    """

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
        nullable=False,
    )


class VectorMixin:
    """
    Mixin for vector embeddings using pgvector.

    Attributes:
        embedding: Vector embedding field
    """

    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(768),  # Default dimension for text embeddings
        nullable=True,
    )
