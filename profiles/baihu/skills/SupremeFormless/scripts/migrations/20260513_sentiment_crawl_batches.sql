CREATE SCHEMA IF NOT EXISTS sf;

CREATE TABLE IF NOT EXISTS sf.sentiment_crawl_batch (
    batch_id UUID PRIMARY KEY,
    source VARCHAR(32) NOT NULL,
    schedule_slot VARCHAR(32),
    started_at TIMESTAMP NOT NULL DEFAULT now(),
    finished_at TIMESTAMP,
    status VARCHAR(32) NOT NULL,
    expected_count INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    skip_reason TEXT,
    CONSTRAINT sentiment_crawl_batch_source_check
        CHECK (source IN ('xueqiu', 'jiuyan')),
    CONSTRAINT sentiment_crawl_batch_schedule_slot_check
        CHECK (schedule_slot IS NULL OR schedule_slot IN ('noon', 'evening')),
    CONSTRAINT sentiment_crawl_batch_status_check
        CHECK (status IN ('running', 'completed', 'partial', 'skipped', 'failed')),
    CONSTRAINT sentiment_crawl_batch_counts_check
        CHECK (expected_count >= 0 AND success_count >= 0 AND error_count >= 0)
);

CREATE TABLE IF NOT EXISTS sf.sentiment_crawl_batch_item (
    id SERIAL PRIMARY KEY,
    batch_id UUID NOT NULL REFERENCES sf.sentiment_crawl_batch(batch_id) ON DELETE CASCADE,
    ts_code VARCHAR(20),
    name VARCHAR(128),
    status VARCHAR(32) NOT NULL,
    total_posts INTEGER NOT NULL DEFAULT 0,
    relevant_posts INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    diagnostics JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT sentiment_crawl_batch_item_status_check
        CHECK (status IN ('success', 'failed', 'skipped')),
    CONSTRAINT sentiment_crawl_batch_item_counts_check
        CHECK (total_posts >= 0 AND relevant_posts >= 0)
);

CREATE INDEX IF NOT EXISTS idx_sentiment_crawl_batch_source_started
    ON sf.sentiment_crawl_batch (source, started_at DESC);

CREATE INDEX IF NOT EXISTS idx_sentiment_crawl_batch_item_batch
    ON sf.sentiment_crawl_batch_item (batch_id);

CREATE INDEX IF NOT EXISTS idx_sentiment_crawl_batch_item_stock
    ON sf.sentiment_crawl_batch_item (ts_code);
