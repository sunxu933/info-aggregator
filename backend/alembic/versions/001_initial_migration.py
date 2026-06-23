"""Initial migration

Create all database tables with pgvector support for embeddings.

Revision ID: 001
Revises:
Create Date: 2026-06-15

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create all tables, indexes, and extensions."""

    # ========== Create pgvector extension ==========
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # ========== Create sources table ==========
    op.create_table(
        "sources",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "source_type",
            sa.String(),
            nullable=False,
            comment="RSS, BLOG, NEWS, FORUM, etc.",
        ),
        sa.Column(
            "category",
            sa.String(),
            nullable=True,
            comment="Technology, Business, Science, etc.",
        ),
        sa.Column(
            "language",
            sa.String(),
            nullable=True,
            default="en",
            comment="ISO language code",
        ),
        sa.Column("domain", sa.String(), nullable=True, comment="Extracted domain"),
        sa.Column("favicon_url", sa.String(), nullable=True),
        sa.Column(
            "active",
            sa.Boolean(),
            nullable=False,
            default=True,
            server_default="true",
        ),
        sa.Column(
            "fetch_frequency",
            sa.Integer(),
            nullable=True,
            comment="Minutes between fetches",
        ),
        sa.Column("last_fetched_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_fetch_status", sa.String(), nullable=True),
        sa.Column("error_count", sa.Integer(), nullable=False, default=0, server_default="0"),
        sa.Column(
            "quality_score",
            sa.Float(),
            nullable=True,
            comment="Average quality score (0-1)",
        ),
        sa.Column("discovery_method", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # Sources indexes
    op.create_index("ix_sources_url", "sources", ["url"], unique=True)
    op.create_index("ix_sources_source_type", "sources", ["source_type"])
    op.create_index("ix_sources_category", "sources", ["category"])
    op.create_index("ix_sources_active", "sources", ["active"])
    op.create_index("ix_sources_last_fetched_at", "sources", ["last_fetched_at"])
    op.create_index("ix_sources_quality_score", "sources", ["quality_score"])
    op.create_index("ix_sources_created_at", "sources", ["created_at"])

    # ========== Create source_tags table ==========
    op.create_table(
        "source_tags",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("name", sa.String(), nullable=False, unique=True),
        sa.Column("slug", sa.String(), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("color", sa.String(), nullable=True, comment="Hex color for UI"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # ========== Create source_tag_mappings table (many-to-many) ==========
    op.create_table(
        "source_tag_mappings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "tag_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tag_id"], ["source_tags.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("source_id", "tag_id", name="unique_source_tag"),
    )

    # ========== Create items table (content items) ==========
    op.create_table(
        "items",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("title", sa.String(), nullable=False),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("author", sa.String(), nullable=True),
        sa.Column(
            "published_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("content_hash", sa.String(), nullable=True, comment="SHA256 for deduplication"),
        sa.Column(
            "status",
            sa.String(),
            nullable=False,
            default="pending",
            server_default="pending",
            comment="pending, processed, failed",
        ),
        sa.Column(
            "reading_time_minutes",
            sa.Integer(),
            nullable=True,
            comment="Estimated reading time",
        ),
        sa.Column("image_url", sa.String(), nullable=True),
        sa.Column("canonical_url", sa.String(), nullable=True),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="CASCADE"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # Items indexes
    op.create_index("ix_items_url", "items", ["url"])
    op.create_index("ix_items_content_hash", "items", ["content_hash"])
    op.create_index("ix_items_source_id", "items", ["source_id"])
    op.create_index("ix_items_published_at", "items", ["published_at"])
    op.create_index("ix_items_status", "items", ["status"])
    op.create_index("ix_items_fetched_at", "items", ["fetched_at"])
    op.create_index("ix_items_created_at", "items", ["created_at"])

    # ========== Create quality_scores table ==========
    op.create_table(
        "quality_scores",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "item_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "overall_score",
            sa.Float(),
            nullable=False,
            comment="Overall quality score (0-1)",
        ),
        sa.Column(
            "relevance_score",
            sa.Float(),
            nullable=True,
            comment="Topic relevance score (0-1)",
        ),
        sa.Column(
            "credibility_score",
            sa.Float(),
            nullable=True,
            comment="Source credibility score (0-1)",
        ),
        sa.Column(
            "freshness_score",
            sa.Float(),
            nullable=True,
            comment="Content freshness score (0-1)",
        ),
        sa.Column(
            "engagement_score",
            sa.Float(),
            nullable=True,
            comment="Predicted engagement score (0-1)",
        ),
        sa.Column(
            "originality_score",
            sa.Float(),
            nullable=True,
            comment="Content originality score (0-1)",
        ),
        sa.Column("scoring_model", sa.String(), nullable=True, comment="LLM model used"),
        sa.Column("scoring_version", sa.String(), nullable=True),
        sa.Column("scoring_metadata", sa.JSON(), nullable=True),
        sa.Column("scored_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
    )

    # Quality scores indexes
    op.create_index("ix_quality_scores_item_id", "quality_scores", ["item_id"], unique=True)
    op.create_index("ix_quality_scores_overall_score", "quality_scores", ["overall_score"])
    op.create_index("ix_quality_scores_scored_at", "quality_scores", ["scored_at"])

    # ========== Create item_embeddings table (pgvector) ==========
    op.create_table(
        "item_embeddings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "item_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "embedding",
            postgresql.ARRAY(sa.Float(), dimensions=768),
            nullable=False,
            comment="768-dim vector for semantic search (bge-base-en-v1.5)",
        ),
        sa.Column("embedding_model", sa.String(), nullable=True),
        sa.Column("embedding_version", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
    )

    # Vector index using ivfflat
    # Note: ivfflat requires a threshold of samples before creating
    # We'll create it after initial data is populated
    # op.execute("""
    #     CREATE INDEX ix_item_embeddings_embedding_ivfflat
    #     ON item_embeddings
    #     USING ivfflat (embedding vector_cosine_ops)
    #     WITH (lists = 100)
    # """)

    # Alternative: Create HNSW index for better performance
    op.execute("""
        CREATE INDEX ix_item_embeddings_embedding_hnsw
        ON item_embeddings
        USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
    """)

    # ========== Create item_tags table (many-to-many for items) ==========
    op.create_table(
        "item_tag_mappings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "item_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "tag_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column("score", sa.Float(), nullable=True, comment="Relevance score from LLM"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tag_id"], ["source_tags.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("item_id", "tag_id", name="unique_item_tag"),
    )

    op.create_index("ix_item_tag_mappings_item_id", "item_tag_mappings", ["item_id"])
    op.create_index("ix_item_tag_mappings_tag_id", "item_tag_mappings", ["tag_id"])

    # ========== Create fetch_queue table (Celery task tracking) ==========
    op.create_table(
        "fetch_queue",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column(
            "task_type",
            sa.String(),
            nullable=False,
            comment="fetch_content, score_quality, etc.",
        ),
        sa.Column(
            "priority",
            sa.Integer(),
            nullable=False,
            default=5,
            server_default="5",
            comment="1=high, 5=normal, 10=low",
        ),
        sa.Column(
            "status",
            sa.String(),
            nullable=False,
            default="pending",
            server_default="pending",
            comment="pending, processing, completed, failed",
        ),
        sa.Column("task_id", sa.String(), nullable=True, comment="Celery task ID"),
        sa.Column("payload", sa.JSON(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("retry_count", sa.Integer(), nullable=False, default=0, server_default="0"),
        sa.Column(
            "scheduled_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="When to execute",
        ),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column(
            "completed_at",
            sa.DateTime(timezone=True),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="SET NULL"),
    )

    op.create_index("ix_fetch_queue_status", "fetch_queue", ["status"])
    op.create_index("ix_fetch_queue_priority", "fetch_queue", ["priority"])
    op.create_index("ix_fetch_queue_scheduled_at", "fetch_queue", ["scheduled_at"])
    op.create_index("ix_fetch_queue_task_type", "fetch_queue", ["task_type"])
    op.create_index("ix_fetch_queue_source_id", "fetch_queue", ["source_id"])

    # ========== Create user_feeds table (personalized feeds) ==========
    op.create_table(
        "user_feeds",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("user_id", sa.String(), nullable=False, comment="External user ID"),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "filter_config",
            sa.JSON(),
            nullable=True,
            comment="Categories, tags, keywords, etc.",
        ),
        sa.Column(
            "sort_order",
            sa.String(),
            nullable=False,
            default="quality",
            server_default="quality",
            comment="quality, relevance, freshness",
        ),
        sa.Column(
            "is_default",
            sa.Boolean(),
            nullable=False,
            default=False,
            server_default="false",
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    op.create_index("ix_user_feeds_user_id", "user_feeds", ["user_id"])
    op.create_index("ix_user_feeds_is_default", "user_feeds", ["is_default"])

    # ========== Create feed_sources table (sources in user feeds) ==========
    op.create_table(
        "feed_sources",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "feed_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "source_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
        sa.Column(
            "boost_score",
            sa.Float(),
            nullable=True,
            default=1.0,
            server_default="1.0",
            comment="Multiplier for this source in feed",
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["feed_id"], ["user_feeds.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["source_id"], ["sources.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("feed_id", "source_id", name="unique_feed_source"),
    )

    op.create_index("ix_feed_sources_feed_id", "feed_sources", ["feed_id"])
    op.create_index("ix_feed_sources_source_id", "feed_sources", ["source_id"])

    # ========== Create analytics_events table (optional) ==========
    op.create_table(
        "analytics_events",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("user_id", sa.String(), nullable=True),
        sa.Column(
            "event_type",
            sa.String(),
            nullable=False,
            comment="view, click, save, share, etc.",
        ),
        sa.Column(
            "item_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
        sa.Column("session_id", sa.String(), nullable=True),
        sa.Column("metadata", sa.JSON(), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.ForeignKeyConstraint(["item_id"], ["items.id"], ondelete="SET NULL"),
    )

    op.create_index("ix_analytics_events_user_id", "analytics_events", ["user_id"])
    op.create_index("ix_analytics_events_item_id", "analytics_events", ["item_id"])
    op.create_index("ix_analytics_events_event_type", "analytics_events", ["event_type"])
    op.create_index("ix_analytics_events_occurred_at", "analytics_events", ["occurred_at"])


def downgrade() -> None:
    """Drop all tables and extensions in reverse order."""

    # Drop analytics_events
    op.drop_index("ix_analytics_events_occurred_at", table_name="analytics_events")
    op.drop_index("ix_analytics_events_event_type", table_name="analytics_events")
    op.drop_index("ix_analytics_events_item_id", table_name="analytics_events")
    op.drop_index("ix_analytics_events_user_id", table_name="analytics_events")
    op.drop_table("analytics_events")

    # Drop feed_sources
    op.drop_index("ix_feed_sources_source_id", table_name="feed_sources")
    op.drop_index("ix_feed_sources_feed_id", table_name="feed_sources")
    op.drop_table("feed_sources")

    # Drop user_feeds
    op.drop_index("ix_user_feeds_is_default", table_name="user_feeds")
    op.drop_index("ix_user_feeds_user_id", table_name="user_feeds")
    op.drop_table("user_feeds")

    # Drop fetch_queue
    op.drop_index("ix_fetch_queue_source_id", table_name="fetch_queue")
    op.drop_index("ix_fetch_queue_task_type", table_name="fetch_queue")
    op.drop_index("ix_fetch_queue_scheduled_at", table_name="fetch_queue")
    op.drop_index("ix_fetch_queue_priority", table_name="fetch_queue")
    op.drop_index("ix_fetch_queue_status", table_name="fetch_queue")
    op.drop_table("fetch_queue")

    # Drop item_tag_mappings
    op.drop_index("ix_item_tag_mappings_tag_id", table_name="item_tag_mappings")
    op.drop_index("ix_item_tag_mappings_item_id", table_name="item_tag_mappings")
    op.drop_table("item_tag_mappings")

    # Drop item_embeddings (including vector index)
    op.execute("DROP INDEX IF EXISTS ix_item_embeddings_embedding_hnsw")
    op.drop_table("item_embeddings")

    # Drop quality_scores
    op.drop_index("ix_quality_scores_scored_at", table_name="quality_scores")
    op.drop_index("ix_quality_scores_overall_score", table_name="quality_scores")
    op.drop_index("ix_quality_scores_item_id", table_name="quality_scores")
    op.drop_table("quality_scores")

    # Drop items
    op.drop_index("ix_items_created_at", table_name="items")
    op.drop_index("ix_items_fetched_at", table_name="items")
    op.drop_index("ix_items_status", table_name="items")
    op.drop_index("ix_items_published_at", table_name="items")
    op.drop_index("ix_items_source_id", table_name="items")
    op.drop_index("ix_items_content_hash", table_name="items")
    op.drop_index("ix_items_url", table_name="items")
    op.drop_table("items")

    # Drop source_tag_mappings
    op.drop_table("source_tag_mappings")

    # Drop source_tags
    op.drop_table("source_tags")

    # Drop sources
    op.drop_index("ix_sources_created_at", table_name="sources")
    op.drop_index("ix_sources_quality_score", table_name="sources")
    op.drop_index("ix_sources_last_fetched_at", table_name="sources")
    op.drop_index("ix_sources_active", table_name="sources")
    op.drop_index("ix_sources_category", table_name="sources")
    op.drop_index("ix_sources_source_type", table_name="sources")
    op.drop_index("ix_sources_url", table_name="sources")
    op.drop_table("sources")

    # Drop pgvector extension
    op.execute("DROP EXTENSION IF EXISTS vector")
