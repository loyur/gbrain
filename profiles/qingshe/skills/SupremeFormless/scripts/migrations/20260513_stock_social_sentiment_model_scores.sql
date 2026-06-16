-- Add multi-model sentiment scoring metadata to stock social sentiment.

ALTER TABLE sf.stock_social_sentiment
    ADD COLUMN IF NOT EXISTS model_scores JSONB DEFAULT '{}',
    ADD COLUMN IF NOT EXISTS confidence NUMERIC(5,4) DEFAULT 0,
    ADD COLUMN IF NOT EXISTS model_version VARCHAR;
