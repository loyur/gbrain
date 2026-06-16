CREATE SCHEMA IF NOT EXISTS sf;

CREATE TABLE IF NOT EXISTS sf.data_source_health (
    id BIGSERIAL PRIMARY KEY,
    table_name TEXT NOT NULL,
    interface_name TEXT NOT NULL,
    source TEXT NOT NULL,
    source_tier TEXT NOT NULL,
    ts_code TEXT NOT NULL DEFAULT '',
    last_success_at TIMESTAMPTZ,
    row_count INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (table_name, interface_name, source, ts_code)
);

