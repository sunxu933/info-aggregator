-- ============================================================================
-- Info Aggregator - PostgreSQL Database Initialization Script
-- ============================================================================
-- This script creates the initial database schema for the Info Aggregator
-- platform, including all tables, indexes, foreign keys, and constraints.
--
-- Requirements:
-- - PostgreSQL 14+
-- - pgvector extension (https://github.com/pgvector/pgvector)
--
-- Usage:
--   psql -U postgres -d info_aggregator -f init.sql
-- ============================================================================

-- ============================================================================
-- EXTENSIONS
-- ============================================================================

-- Enable pgvector for vector similarity search
CREATE EXTENSION IF NOT EXISTS vector;

-- Enable UUID generation functions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ============================================================================
-- SOURCES AND RELATED TABLES
-- ============================================================================

-- sources: Information sources (RSS feeds, blogs, news sites, forums)
CREATE TABLE IF NOT EXISTS sources (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    url VARCHAR(2048) NOT NULL UNIQUE,
    title VARCHAR(500),
    description TEXT,
    source_type VARCHAR(50) NOT NULL,           -- RSS, BLOG, NEWS, FORUM, API, etc.
    category VARCHAR(100),                       -- Technology, Business, Science, etc.
    language VARCHAR(10) DEFAULT 'en',          -- ISO language code (en, zh, etc.)
    domain VARCHAR(255),                        -- Extracted domain from URL
    favicon_url VARCHAR(2048),
    active BOOLEAN NOT NULL DEFAULT TRUE,
    fetch_frequency INTEGER,                     -- Minutes between fetches
    last_fetched_at TIMESTAMP WITH TIME ZONE,
    last_fetch_status VARCHAR(50),              -- success, error, timeout, etc.
    error_count INTEGER NOT NULL DEFAULT 0,
    quality_score FLOAT,                         -- Average quality score (0-1)
    discovery_method VARCHAR(100),               -- seed, link_diffusion, rss_directory, etc.
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

-- Sources indexes
CREATE INDEX IF NOT EXISTS ix_sources_source_type ON sources(source_type);
CREATE INDEX IF NOT EXISTS ix_sources_category ON sources(category);
CREATE INDEX IF NOT EXISTS ix_sources_language ON sources(language);
CREATE INDEX IF NOT EXISTS ix_sources_domain ON sources(domain);
CREATE INDEX IF NOT EXISTS ix_sources_active ON sources(active);
CREATE INDEX IF NOT EXISTS ix_sources_last_fetched_at ON sources(last_fetched_at);
CREATE INDEX IF NOT EXISTS ix_sources_quality_score ON sources(quality_score);
CREATE INDEX IF NOT EXISTS ix_sources_discovery_method ON sources(discovery_method);
CREATE INDEX IF NOT EXISTS ix_sources_created_at ON sources(created_at);

-- Sources comments
COMMENT ON TABLE sources IS 'Information sources that can be fetched for content';
COMMENT ON COLUMN sources.source_type IS 'Type of source: RSS, BLOG, NEWS, FORUM, API, etc.';
COMMENT ON COLUMN sources.category IS 'High-level categorization for filtering and display';
COMMENT ON COLUMN sources.language IS 'ISO 639-1 language code';
COMMENT ON COLUMN sources.fetch_frequency IS 'Suggested fetch interval in minutes';
COMMENT ON COLUMN sources.quality_score IS 'Historical average quality score (0.0-1.0)';
COMMENT ON COLUMN sources.discovery_method IS 'How this source was discovered';

-- source_tags: Tags for categorizing sources
CREATE TABLE IF NOT EXISTS source_tags (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL UNIQUE,
    slug VARCHAR(100) NOT NULL UNIQUE,
    description TEXT,
    color VARCHAR(7),                            -- Hex color for UI display
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_source_tags_slug ON source_tags(slug);

COMMENT ON TABLE source_tags IS 'Tags for categorizing and filtering sources';

-- source_tag_mappings: Many-to-many relationship between sources and tags
CREATE TABLE IF NOT EXISTS source_tag_mappings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id UUID NOT NULL,
    tag_id UUID NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES source_tags(id) ON DELETE CASCADE,
    UNIQUE (source_id, tag_id)
);

CREATE INDEX IF NOT EXISTS ix_source_tag_mappings_source_id ON source_tag_mappings(source_id);
CREATE INDEX IF NOT EXISTS ix_source_tag_mappings_tag_id ON source_tag_mappings(tag_id);

COMMENT ON TABLE source_tag_mappings IS 'Many-to-many mapping of sources to tags';

-- ============================================================================
-- CONTENT ITEMS
-- ============================================================================

-- items: Fetched content items (articles, posts, etc.)
CREATE TABLE IF NOT EXISTS items (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id UUID NOT NULL,
    url VARCHAR(2048) NOT NULL,
    title VARCHAR(1000) NOT NULL,
    content TEXT,
    summary TEXT,
    author VARCHAR(500),
    published_at TIMESTAMP WITH TIME ZONE,
    fetched_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    content_hash VARCHAR(64),                    -- SHA256 hash for deduplication
    status VARCHAR(20) NOT NULL DEFAULT 'pending', -- pending, processed, failed
    reading_time_minutes INTEGER,                 -- Estimated reading time
    image_url VARCHAR(2048),
    canonical_url VARCHAR(2048),                  -- Original URL if different from access URL
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE
);

-- Items indexes
CREATE INDEX IF NOT EXISTS ix_items_url ON items(url);
CREATE INDEX IF NOT EXISTS ix_items_source_id ON items(source_id);
CREATE INDEX IF NOT EXISTS ix_items_published_at ON items(published_at DESC);
CREATE INDEX IF NOT EXISTS ix_items_fetched_at ON items(fetched_at DESC);
CREATE INDEX IF NOT EXISTS ix_items_status ON items(status);
CREATE INDEX IF NOT EXISTS ix_items_content_hash ON items(content_hash);
CREATE INDEX IF NOT EXISTS ix_items_created_at ON items(created_at DESC);

-- Partial indexes for common queries
CREATE INDEX IF NOT EXISTS ix_items_published_published ON items(published_at DESC) WHERE status = 'processed';
CREATE INDEX IF NOT EXISTS ix_items_active_source ON items(source_id) WHERE status = 'processed';

COMMENT ON TABLE items IS 'Fetched content items from sources';
COMMENT ON COLUMN items.content_hash IS 'SHA256 hash of content for deduplication';
COMMENT ON COLUMN items.status IS 'Processing status: pending, processed, failed';
COMMENT ON COLUMN items.reading_time_minutes IS 'Estimated reading time based on content length';
COMMENT ON COLUMN items.canonical_url IS 'Original/permalink URL if different from fetched URL';

-- ============================================================================
-- QUALITY SCORING
-- ============================================================================

-- quality_scores: Quality assessment for items
CREATE TABLE IF NOT EXISTS quality_scores (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    item_id UUID NOT NULL UNIQUE,
    overall_score FLOAT NOT NULL,                -- Overall quality (0-1)
    relevance_score FLOAT,                       -- Topic relevance (0-1)
    credibility_score FLOAT,                     -- Source credibility (0-1)
    freshness_score FLOAT,                       -- Content freshness (0-1)
    engagement_score FLOAT,                     -- Predicted engagement (0-1)
    originality_score FLOAT,                    -- Content originality (0-1)
    scoring_model VARCHAR(100),                  -- LLM model used for scoring
    scoring_version VARCHAR(50),                -- Version of scoring algorithm
    scoring_metadata JSONB,                       -- Additional scoring context
    scored_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE,
    CONSTRAINT fk_quality_scores_item FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE
);

-- Quality scores indexes
CREATE INDEX IF NOT EXISTS ix_quality_scores_item_id ON quality_scores(item_id);
CREATE INDEX IF NOT EXISTS ix_quality_scores_overall_score ON quality_scores(overall_score DESC);
CREATE INDEX IF NOT EXISTS ix_quality_scores_scored_at ON quality_scores(scored_at DESC);

-- Composite index for filtered quality queries
CREATE INDEX IF NOT EXISTS ix_quality_scores_overall_scored ON quality_scores(overall_score DESC, scored_at DESC);

COMMENT ON TABLE quality_scores IS 'Quality assessment scores for content items';
COMMENT ON COLUMN quality_scores.overall_score IS 'Overall quality score (0.0-1.0)';
COMMENT ON COLUMN quality_scores.scoring_metadata IS 'Additional context: feature values, confidence, etc.';

-- ============================================================================
-- VECTOR EMBEDDINGS
-- ============================================================================

-- item_embeddings: Vector embeddings for semantic search
CREATE TABLE IF NOT EXISTS item_embeddings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    item_id UUID NOT NULL UNIQUE,
    embedding vector(768) NOT NULL,               -- 768-dim vector (pgvector type for cosine search)
    embedding_model VARCHAR(100),                -- Model name: bge-base-en-v1.5, etc.
    embedding_version VARCHAR(50),                -- Model version
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE
);

-- HNSW vector index for approximate nearest neighbor search
-- Requires pgvector extension with HNSW support
CREATE INDEX IF NOT EXISTS ix_item_embeddings_embedding_hnsw
    ON item_embeddings
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- Exact search index (fallback for small datasets)
CREATE INDEX IF NOT EXISTS ix_item_embeddings_embedding_exact
    ON item_embeddings
    USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

COMMENT ON TABLE item_embeddings IS 'Vector embeddings for semantic similarity search';
COMMENT ON COLUMN item_embeddings.embedding IS '768-dimensional embedding vector (bge-base-en-v1.5)';
COMMENT ON COLUMN item_embeddings.embedding_model IS 'Name of the embedding model used';

-- ============================================================================
-- ITEM TAGS
-- ============================================================================

-- item_tag_mappings: Many-to-many relationship between items and tags
CREATE TABLE IF NOT EXISTS item_tag_mappings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    item_id UUID NOT NULL,
    tag_id UUID NOT NULL,
    score FLOAT,                                 -- Relevance score from LLM extraction
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE CASCADE,
    FOREIGN KEY (tag_id) REFERENCES source_tags(id) ON DELETE CASCADE,
    UNIQUE (item_id, tag_id)
);

CREATE INDEX IF NOT EXISTS ix_item_tag_mappings_item_id ON item_tag_mappings(item_id);
CREATE INDEX IF NOT EXISTS ix_item_tag_mappings_tag_id ON item_tag_mappings(tag_id);
CREATE INDEX IF NOT EXISTS ix_item_tag_mappings_score ON item_tag_mappings(score DESC);

COMMENT ON TABLE item_tag_mappings IS 'Tags extracted or assigned to content items';
COMMENT ON COLUMN item_tag_mappings.score IS 'Relevance confidence score (0-1) from LLM extraction';

-- ============================================================================
-- FETCH QUEUE (Task Management)
-- ============================================================================

-- fetch_queue: Queue for async content fetching and processing tasks
CREATE TABLE IF NOT EXISTS fetch_queue (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id UUID,
    task_type VARCHAR(50) NOT NULL,              -- fetch_content, score_quality, etc.
    priority INTEGER NOT NULL DEFAULT 5,         -- 1=high, 5=normal, 10=low
    status VARCHAR(20) NOT NULL DEFAULT 'pending', -- pending, processing, completed, failed
    task_id VARCHAR(255),                         -- Celery/async task ID
    payload JSONB,                                -- Task parameters and context
    error_message TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    scheduled_at TIMESTAMP WITH TIME ZONE,         -- When to execute the task
    started_at TIMESTAMP WITH TIME ZONE,
    completed_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE SET NULL
);

-- Fetch queue indexes for task processing
CREATE INDEX IF NOT EXISTS ix_fetch_queue_status ON fetch_queue(status);
CREATE INDEX IF NOT EXISTS ix_fetch_queue_status_priority ON fetch_queue(status, priority);
CREATE INDEX IF NOT EXISTS ix_fetch_queue_scheduled_at ON fetch_queue(scheduled_at) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS ix_fetch_queue_task_type ON fetch_queue(task_type);
CREATE INDEX IF NOT EXISTS ix_fetch_queue_source_id ON fetch_queue(source_id);
CREATE INDEX IF NOT EXISTS ix_fetch_queue_task_id ON fetch_queue(task_id);

COMMENT ON TABLE fetch_queue IS 'Queue for async content fetching and processing tasks';
COMMENT ON COLUMN fetch_queue.priority IS 'Task priority: 1=high, 5=normal, 10=low';
COMMENT ON COLUMN fetch_queue.status IS 'Task status: pending, processing, completed, failed';

-- ============================================================================
-- USER FEEDS (Personalization)
-- ============================================================================

-- user_feeds: Custom feed configurations for users
CREATE TABLE IF NOT EXISTS user_feeds (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id VARCHAR(255) NOT NULL,               -- External user identifier
    name VARCHAR(200) NOT NULL,
    description TEXT,
    filter_config JSONB,                          -- Categories, tags, keywords, sources
    sort_order VARCHAR(20) NOT NULL DEFAULT 'quality', -- quality, relevance, freshness
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_user_feeds_user_id ON user_feeds(user_id);
CREATE INDEX IF NOT EXISTS ix_user_feeds_is_default ON user_feeds(user_id, is_default) WHERE is_default = TRUE;

COMMENT ON TABLE user_feeds IS 'User-defined personalized feed configurations';
COMMENT ON COLUMN user_feeds.user_id IS 'External user identifier from auth system';
COMMENT ON COLUMN user_feeds.filter_config IS 'JSON config for filtering: categories, tags, keywords, sources, etc.';
COMMENT ON COLUMN user_feeds.sort_order IS 'Default sort: quality, relevance, freshness, custom';

-- feed_sources: Sources included in user feeds
CREATE TABLE IF NOT EXISTS feed_sources (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    feed_id UUID NOT NULL,
    source_id UUID NOT NULL,
    boost_score FLOAT DEFAULT 1.0,                -- Multiplier for this source's items
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    FOREIGN KEY (feed_id) REFERENCES user_feeds(id) ON DELETE CASCADE,
    FOREIGN KEY (source_id) REFERENCES sources(id) ON DELETE CASCADE,
    UNIQUE (feed_id, source_id)
);

CREATE INDEX IF NOT EXISTS ix_feed_sources_feed_id ON feed_sources(feed_id);
CREATE INDEX IF NOT EXISTS ix_feed_sources_source_id ON feed_sources(source_id);

COMMENT ON TABLE feed_sources IS 'Sources included in user feeds with optional boost scores';
COMMENT ON COLUMN feed_sources.boost_score IS 'Multiplier for this source in feed ranking (default: 1.0)';

-- ============================================================================
-- ANALYTICS
-- ============================================================================

-- analytics_events: User interaction events for learning and analytics
CREATE TABLE IF NOT EXISTS analytics_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id VARCHAR(255),
    event_type VARCHAR(50) NOT NULL,             -- view, click, save, share, dismiss, etc.
    item_id UUID,
    session_id VARCHAR(255),
    metadata JSONB,                              -- Additional event context
    occurred_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    FOREIGN KEY (item_id) REFERENCES items(id) ON DELETE SET NULL
);

-- Analytics indexes for aggregation queries
CREATE INDEX IF NOT EXISTS ix_analytics_events_user_id ON analytics_events(user_id);
CREATE INDEX IF NOT EXISTS ix_analytics_events_item_id ON analytics_events(item_id);
CREATE INDEX IF NOT EXISTS ix_analytics_events_event_type ON analytics_events(event_type);
CREATE INDEX IF NOT EXISTS ix_analytics_events_occurred_at ON analytics_events(occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_analytics_events_session_id ON analytics_events(session_id);

-- Composite index for user engagement analysis
CREATE INDEX IF NOT EXISTS ix_analytics_events_user_occurred ON analytics_events(user_id, occurred_at DESC);

COMMENT ON TABLE analytics_events IS 'User interaction events for analytics and personalization';
COMMENT ON COLUMN analytics_events.event_type IS 'Event type: view, click, save, share, dismiss, etc.';
COMMENT ON COLUMN analytics_events.session_id IS 'Session identifier for grouping events';

-- ============================================================================
-- TRIGGERS AND FUNCTIONS
-- ============================================================================

-- Function to update updated_at timestamp
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- Apply updated_at trigger to all relevant tables
DROP TRIGGER IF EXISTS update_sources_updated_at ON sources;
CREATE TRIGGER update_sources_updated_at
    BEFORE UPDATE ON sources
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_source_tags_updated_at ON source_tags;
CREATE TRIGGER update_source_tags_updated_at
    BEFORE UPDATE ON source_tags
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_items_updated_at ON items;
CREATE TRIGGER update_items_updated_at
    BEFORE UPDATE ON items
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_quality_scores_updated_at ON quality_scores;
CREATE TRIGGER update_quality_scores_updated_at
    BEFORE UPDATE ON quality_scores
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_item_embeddings_updated_at ON item_embeddings;
CREATE TRIGGER update_item_embeddings_updated_at
    BEFORE UPDATE ON item_embeddings
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_user_feeds_updated_at ON user_feeds;
CREATE TRIGGER update_user_feeds_updated_at
    BEFORE UPDATE ON user_feeds
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

DROP TRIGGER IF EXISTS update_fetch_queue_updated_at ON fetch_queue;
CREATE TRIGGER update_fetch_queue_updated_at
    BEFORE UPDATE ON fetch_queue
    FOR EACH ROW
    EXECUTE FUNCTION update_updated_at_column();

-- ============================================================================
-- INITIALIZATION DATA
-- ============================================================================

-- Insert default source tags
INSERT INTO source_tags (name, slug, description, color) VALUES
    ('Technology', 'technology', 'Technology and tech-related content', '#3B82F6'),
    ('Business', 'business', 'Business, finance, and entrepreneurship', '#10B981'),
    ('Science', 'science', 'Scientific research and discoveries', '#8B5CF6'),
    ('Health', 'health', 'Health, medicine, and wellness', '#EF4444'),
    ('AI & ML', 'ai-ml', 'Artificial Intelligence and Machine Learning', '#6366F1'),
    ('Programming', 'programming', 'Software development and coding', '#F59E0B'),
    ('Design', 'design', 'Design and user experience', '#EC4899'),
    ('News', 'news', 'General news and current events', '#64748B')
ON CONFLICT (name) DO NOTHING;

-- ============================================================================
-- VIEWS (Common Query Patterns)
-- ============================================================================

-- View: Active sources with their latest fetch status
CREATE OR REPLACE VIEW active_sources_with_status AS
SELECT
    s.id,
    s.url,
    s.title,
    s.source_type,
    s.category,
    s.language,
    s.domain,
    s.active,
    s.fetch_frequency,
    s.last_fetched_at,
    s.last_fetch_status,
    s.error_count,
    s.quality_score,
    s.created_at,
    COUNT(DISTINCT i.id) AS item_count,
    MAX(i.fetched_at) AS latest_item_fetched
FROM sources s
LEFT JOIN items i ON s.id = i.source_id
WHERE s.active = TRUE
GROUP BY s.id;

COMMENT ON VIEW active_sources_with_status IS 'Active sources with aggregated fetch statistics';

-- View: Items with quality scores ready for display
CREATE OR REPLACE VIEW items_with_quality AS
SELECT
    i.id,
    i.source_id,
    i.url,
    i.title,
    i.summary,
    i.author,
    i.published_at,
    i.image_url,
    i.reading_time_minutes,
    s.title AS source_title,
    s.domain AS source_domain,
    s.category AS source_category,
    qs.overall_score,
    qs.relevance_score,
    qs.credibility_score,
    qs.freshness_score,
    i.created_at
FROM items i
INNER JOIN sources s ON i.source_id = s.id
LEFT JOIN quality_scores qs ON i.id = qs.item_id
WHERE i.status = 'processed'
ORDER BY i.published_at DESC;

COMMENT ON VIEW items_with_quality IS 'Processed items with quality scores for display';

-- View: Feed queue summary for monitoring
CREATE OR REPLACE VIEW fetch_queue_summary AS
SELECT
    task_type,
    status,
    COUNT(*) AS count,
    AVG(priority) AS avg_priority,
    MIN(scheduled_at) AS next_scheduled,
    MAX(completed_at) AS last_completed
FROM fetch_queue
GROUP BY task_type, status
ORDER BY task_type, status;

COMMENT ON VIEW fetch_queue_summary IS 'Summary of task queue by type and status';

-- ============================================================================
-- GRANTS (Adjust for your environment)
-- ============================================================================

-- Uncomment and adjust for your application user
-- GRANT CONNECT ON DATABASE info_aggregator TO info_aggregator_app;
-- GRANT USAGE ON SCHEMA public TO info_aggregator_app;
-- GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO info_aggregator_app;
-- GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO info_aggregator_app;
-- ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO info_aggregator_app;
-- ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO info_aggregator_app;

-- ============================================================================
-- COMPLETE
-- ============================================================================

-- Display summary
SELECT
    'Database initialization complete!' AS status,
    COUNT(DISTINCT table_name) AS tables_created
FROM information_schema.tables
WHERE table_schema = 'public'
AND table_name IN (
    'sources', 'source_tags', 'source_tag_mappings',
    'items', 'quality_scores', 'item_embeddings', 'item_tag_mappings',
    'fetch_queue', 'user_feeds', 'feed_sources', 'analytics_events'
);
