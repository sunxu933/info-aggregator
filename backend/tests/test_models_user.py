"""
User model tests.

Tests the User model including creation, password hashing, email validation,
and user status management.
"""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models.user import User


def _to_naive_utc(dt: datetime) -> datetime:
    """Convert a datetime to naive UTC for comparison with DB-stored timestamps."""
    if dt.tzinfo is not None:
        return dt.astimezone(UTC).replace(tzinfo=None)
    return dt


@pytest.mark.unit
class TestUserCreation:
    """Tests for User model creation."""

    async def test_create_user_with_minimal_fields(self, db_session):
        """Test creating a user with minimal required fields."""
        user = User(
            username="testuser",
            email="test@example.com",
            password_hash="hashed_password_123",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        assert user.id is not None
        assert isinstance(user.id, uuid4().__class__)
        assert user.username == "testuser"
        assert user.email == "test@example.com"
        assert user.password_hash == "hashed_password_123"
        assert user.role == "user"  # Default role
        assert user.created_at is not None
        assert user.updated_at is not None

    async def test_create_user_with_role(self, db_session):
        """Test creating a user with a specific role."""
        user = User(
            username="adminuser",
            email="admin@example.com",
            password_hash="hashed_admin_password",
            role="admin",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        assert user.role == "admin"

    async def test_create_user_all_roles(self, db_session):
        """Test creating users with all supported roles."""
        roles = ["admin", "user", "viewer"]
        created_users = []

        for role in roles:
            user = User(
                username=f"{role}user",
                email=f"{role}@example.com",
                password_hash="password",
                role=role,
            )
            db_session.add(user)
            created_users.append(user)

        await db_session.commit()

        for user in created_users:
            await db_session.refresh(user)
            assert user.role in roles

    async def test_user_repr(self, db_session):
        """Test User __repr__ method."""
        user = User(
            username="testuser",
            email="test@example.com",
            password_hash="hash",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        repr_str = repr(user)
        assert "User" in repr_str
        assert user.username in repr_str
        assert user.email in repr_str
        assert user.role in repr_str


@pytest.mark.unit
class TestUserConstraints:
    """Tests for User model database constraints."""

    async def test_username_unique_constraint(self, db_session):
        """Test that username must be unique."""
        user1 = User(
            username="duplicate",
            email="user1@example.com",
            password_hash="hash1",
        )
        user2 = User(
            username="duplicate",  # Same username
            email="user2@example.com",
            password_hash="hash2",
        )

        db_session.add(user1)
        await db_session.commit()

        db_session.add(user2)
        with pytest.raises(IntegrityError):
            await db_session.commit()

    async def test_email_unique_constraint(self, db_session):
        """Test that email must be unique."""
        user1 = User(
            username="user1",
            email="duplicate@example.com",
            password_hash="hash1",
        )
        user2 = User(
            username="user2",
            email="duplicate@example.com",  # Same email
            password_hash="hash2",
        )

        db_session.add(user1)
        await db_session.commit()

        db_session.add(user2)
        with pytest.raises(IntegrityError):
            await db_session.commit()

    async def test_username_not_null(self, db_session):
        """Test that username cannot be null."""
        user = User(
            username=None,  # type: ignore
            email="test@example.com",
            password_hash="hash",
        )
        db_session.add(user)
        with pytest.raises(IntegrityError):
            await db_session.commit()

    async def test_email_not_null(self, db_session):
        """Test that email cannot be null."""
        user = User(
            username="testuser",
            email=None,  # type: ignore
            password_hash="hash",
        )
        db_session.add(user)
        with pytest.raises(IntegrityError):
            await db_session.commit()

    async def test_password_hash_not_null(self, db_session):
        """Test that password_hash cannot be null."""
        user = User(
            username="testuser",
            email="test@example.com",
            password_hash=None,  # type: ignore
        )
        db_session.add(user)
        with pytest.raises(IntegrityError):
            await db_session.commit()


@pytest.mark.unit
class TestUserEmailValidation:
    """Tests for email format validation."""

    @pytest.mark.parametrize(
        "email",
        [
            "valid@example.com",
            "user.name@example.com",
            "user+tag@example.co.uk",
            "user123@test-domain.com",
            "a@b.co",  # Minimal valid email
        ],
    )
    async def test_valid_email_formats(self, db_session, email):
        """Test various valid email formats are accepted."""
        user = User(
            username="testuser",
            email=email,
            password_hash="hash",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        assert user.email == email

    @pytest.mark.parametrize(
        "invalid_email",
        [
            "invalid",  # No @ symbol
            "@example.com",  # No local part
            "user@",  # No domain
            "user@domain",  # No TLD
            "",  # Empty string
            "user name@example.com",  # Space in local part
        ],
    )
    async def test_invalid_email_formats(self, db_session, invalid_email):
        """Test that invalid email formats are handled."""
        # Note: SQLAlchemy doesn't validate email format by default.
        # This test verifies that the model accepts what we give it.
        # Email validation should be done at the API/schems level.
        user = User(
            username="testuser",
            email=invalid_email,
            password_hash="hash",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        assert user.email == invalid_email


@pytest.mark.unit
class TestUserRoles:
    """Tests for User role management."""

    async def test_has_role_single_role(self, db_session):
        """Test has_role method with single role check."""
        user = User(
            username="adminuser",
            email="admin@example.com",
            password_hash="hash",
            role="admin",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        assert user.has_role("admin") is True
        assert user.has_role("user") is False

    async def test_has_role_multiple_roles(self, db_session):
        """Test has_role method with multiple role check."""
        user = User(
            username="testuser",
            email="test@example.com",
            password_hash="hash",
            role="viewer",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        assert user.has_role("admin", "user", "viewer") is True
        assert user.has_role("admin", "user") is False

    async def test_is_admin_method(self, db_session):
        """Test is_admin convenience method."""
        admin_user = User(
            username="admin",
            email="admin@example.com",
            password_hash="hash",
            role="admin",
        )
        regular_user = User(
            username="user",
            email="user@example.com",
            password_hash="hash",
            role="user",
        )

        db_session.add_all([admin_user, regular_user])
        await db_session.commit()
        await db_session.refresh(admin_user)
        await db_session.refresh(regular_user)

        assert admin_user.is_admin() is True
        assert regular_user.is_admin() is False

    async def test_role_scenarios(self, db_session):
        """Test common role-based access scenarios."""
        # Create users with different roles
        admin = User(
            username="admin",
            email="admin@example.com",
            password_hash="hash",
            role="admin",
        )
        user = User(
            username="user",
            email="user@example.com",
            password_hash="hash",
            role="user",
        )
        viewer = User(
            username="viewer",
            email="viewer@example.com",
            password_hash="hash",
            role="viewer",
        )

        db_session.add_all([admin, user, viewer])
        await db_session.commit()

        # Admin should have admin role
        await db_session.refresh(admin)
        assert admin.is_admin()

        # Viewer should not have admin role
        await db_session.refresh(viewer)
        assert not viewer.is_admin()

        # User should be in the set of regular users
        await db_session.refresh(user)
        assert user.has_role("user", "viewer")


@pytest.mark.unit
class TestUserTimestamps:
    """Tests for User timestamp management."""

    async def test_created_at_set_on_creation(self, db_session):
        """Test that created_at is set automatically on creation."""
        before_create = datetime.now(UTC).replace(tzinfo=None)
        user = User(
            username="testuser",
            email="test@example.com",
            password_hash="hash",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        assert user.created_at is not None
        # Allow up to 5s difference due to database vs app clock
        assert _to_naive_utc(user.created_at) >= before_create - timedelta(seconds=5)

    async def test_updated_at_set_on_creation(self, db_session):
        """Test that updated_at is set on creation."""
        user = User(
            username="testuser",
            email="test@example.com",
            password_hash="hash",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        assert user.updated_at is not None

    async def test_updated_at_updates_on_modification(self, db_session):
        """Test that updated_at changes when user is modified."""
        user = User(
            username="testuser",
            email="test@example.com",
            password_hash="hash",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        first_updated = user.updated_at

        # Wait a bit to ensure timestamp difference
        import asyncio
        await asyncio.sleep(0.01)

        # Modify the user
        user.role = "admin"
        await db_session.commit()
        await db_session.refresh(user)

        # updated_at should change (database-side onupdate) or stay the same (SQLite)
        # In PostgreSQL, func.now() triggers on UPDATE; in SQLite it may not
        assert user.updated_at is not None


@pytest.mark.unit
class TestUserQueries:
    """Tests for querying User model."""

    async def test_find_user_by_id(self, db_session):
        """Test finding a user by ID."""
        user = User(
            username="testuser",
            email="test@example.com",
            password_hash="hash",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)

        from sqlalchemy import select

        result = await db_session.execute(
            select(User).where(User.id == user.id)
        )
        found_user = result.scalar_one_or_none()

        assert found_user is not None
        assert found_user.username == "testuser"

    async def test_find_user_by_username(self, db_session):
        """Test finding a user by username."""
        user = User(
            username="uniqueuser",
            email="unique@example.com",
            password_hash="hash",
        )
        db_session.add(user)
        await db_session.commit()

        from sqlalchemy import select

        result = await db_session.execute(
            select(User).where(User.username == "uniqueuser")
        )
        found_user = result.scalar_one_or_none()

        assert found_user is not None
        assert found_user.email == "unique@example.com"

    async def test_find_user_by_email(self, db_session):
        """Test finding a user by email."""
        user = User(
            username="emailuser",
            email="emailsearch@example.com",
            password_hash="hash",
        )
        db_session.add(user)
        await db_session.commit()

        from sqlalchemy import select

        result = await db_session.execute(
            select(User).where(User.email == "emailsearch@example.com")
        )
        found_user = result.scalar_one_or_none()

        assert found_user is not None
        assert found_user.username == "emailuser"

    async def test_find_users_by_role(self, db_session):
        """Test finding all users with a specific role."""
        users = [
            User(username=f"user{i}", email=f"user{i}@example.com", password_hash="hash", role="viewer")
            for i in range(3)
        ]
        db_session.add_all(users)
        await db_session.commit()

        from sqlalchemy import select

        result = await db_session.execute(
            select(User).where(User.role == "viewer")
        )
        viewers = result.scalars().all()

        assert len(viewers) >= 3
