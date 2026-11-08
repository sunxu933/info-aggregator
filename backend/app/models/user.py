"""
User model for authentication and authorization.

Represents users of the information aggregator system.
"""

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDMixin


class User(Base, UUIDMixin, TimestampMixin):
    """
    User model for system authentication and authorization.

    Attributes:
        id: UUID primary key
        username: Unique username for login
        email: Unique email address
        password_hash: Hashed password (never store plain text)
        role: User role for authorization (admin, user, viewer)
        created_at: Timestamp when user was created
        updated_at: Timestamp when user was last updated
    """

    __tablename__ = "users"

    username: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
    )
    email: Mapped[str] = mapped_column(
        String(255),
        unique=True,
        nullable=False,
    )
    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="user",
    )
    # 微信小程序 openid（静默登录注册）。可空：Web 注册用户没有此字段。
    openid: Mapped[str | None] = mapped_column(
        String(64),
        unique=True,
        nullable=True,
    )

    def __repr__(self) -> str:
        return f"<User(id={self.id}, username='{self.username}', email='{self.email}', role='{self.role}')>"

    def has_role(self, *roles: str) -> bool:
        """
        Check if user has any of the specified roles.

        Args:
            *roles: Variable number of role names to check

        Returns:
            True if user's role matches any of the provided roles
        """
        return self.role in roles

    def is_admin(self) -> bool:
        """Check if user is an admin."""
        return self.role == "admin"
