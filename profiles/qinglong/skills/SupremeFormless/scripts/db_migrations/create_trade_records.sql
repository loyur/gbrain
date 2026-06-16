-- Create QMT trade records table for sf.
-- Safe to run repeatedly.

CREATE SCHEMA IF NOT EXISTS sf;
CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS sf.trade_records (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    ts_code VARCHAR(12) NOT NULL,
    name VARCHAR(64),
    trade_type VARCHAR(8) NOT NULL,
    quantity INTEGER NOT NULL,
    price NUMERIC(14,4) NOT NULL,
    trade_date TIMESTAMP NOT NULL,
    session_id UUID,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_trade_records_ts_code
    ON sf.trade_records(ts_code);

CREATE INDEX IF NOT EXISTS idx_trade_records_session
    ON sf.trade_records(session_id);

CREATE UNIQUE INDEX IF NOT EXISTS idx_trade_records_idempotent
    ON sf.trade_records(session_id, ts_code, trade_type, quantity, price, trade_date);
