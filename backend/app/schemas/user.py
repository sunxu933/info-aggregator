"""
User and authentication schemas.
"""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserBase(BaseModel):
    """Base user schema."""

    username: str = Field(min_length=3, max_length=50, description="Username")
    email: EmailStr = Field(description="Email address")


class UserCreate(UserBase):
    """Schema for user registration."""

    password: str = Field(min_length=6, max_length=128, description="Password")


class UserLogin(BaseModel):
    """Schema for user login."""

    username: str = Field(description="Username or email")
    password: str = Field(description="Password")


class UserResponse(BaseModel):
    """User response schema (no password_hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID = Field(description="User ID")
    username: str = Field(description="Username")
    email: str = Field(description="Email address")
    role: str = Field(description="User role")
    created_at: datetime = Field(description="Creation timestamp")
    updated_at: datetime = Field(description="Last update timestamp")


class TokenResponse(BaseModel):
    """JWT token response."""

    access_token: str = Field(description="JWT access token")
    token_type: str = Field(default="bearer", description="Token type")
    user: UserResponse = Field(description="Authenticated user info")
