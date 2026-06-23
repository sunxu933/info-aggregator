"""
Task-related Pydantic schemas for request/response validation.
"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import TimestampSchema


class TaskBase(BaseModel):
    """Base task schema with common fields."""

    task_type: str = Field(..., description="Task type (discovery, fetch, scoring)")
    domain_id: int | None = Field(None, description="Associated domain ID")
    source_id: int | None = Field(None, description="Associated source ID")
    status: str = Field(default="pending", description="Task status")


class TaskResponse(TaskBase, TimestampSchema):
    """Schema for task response."""

    id: int = Field(..., description="Task ID")
    started_at: datetime | None = Field(None, description="Task start time")
    completed_at: datetime | None = Field(None, description="Task completion time")
    result: dict[str, Any] | None = Field(None, description="Task result")
    error_message: str | None = Field(None, description="Error message if failed")
    model_config = ConfigDict(from_attributes=True)


class TaskListResponse(BaseModel):
    """Schema for task list response."""

    items: list[TaskResponse] = Field(description="List of tasks")
    total: int = Field(..., description="Total number of tasks")
    page: int = Field(..., description="Current page number")
    page_size: int = Field(
        ..., ge=1, le=100, description="Number of items per page"
    )
    pages: int = Field(..., description="Total number of pages")


class TaskTriggerResponse(BaseModel):
    """Schema for task trigger response."""

    task_id: str = Field(..., description="Background task ID")
    task_type: str = Field(..., description="Type of task triggered")
    status: str = Field(default="queued", description="Task queue status")
    message: str = Field(..., description="Status message")
    estimated_time_seconds: int | None = Field(
        None, description="Estimated completion time"
    )


class TaskStatsResponse(BaseModel):
    """Schema for task statistics."""

    total_tasks: int = Field(..., description="Total number of tasks")
    pending_tasks: int = Field(..., description="Pending tasks")
    running_tasks: int = Field(..., description="Running tasks")
    completed_tasks: int = Field(..., description="Completed tasks")
    failed_tasks: int = Field(..., description="Failed tasks")
    avg_duration_seconds: float | None = Field(
        None, description="Average task duration"
    )
