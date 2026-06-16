CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE SCHEMA IF NOT EXISTS hindsight;

CREATE TABLE IF NOT EXISTS hindsight.hindsight_claim (
    hindsight_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    claim_type TEXT NOT NULL,
    ts_code VARCHAR(12),
    theme TEXT,
    hypothesis TEXT NOT NULL,
    thesis_summary TEXT,
    stage TEXT NOT NULL DEFAULT 'S1',
    status TEXT NOT NULL DEFAULT 'draft',
    owner_role TEXT NOT NULL DEFAULT 'system',
    source_run_id TEXT,
    ai_involvement JSONB DEFAULT '{}'::jsonb,
    tags JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS hindsight.hindsight_evidence (
    evidence_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hindsight_id UUID NOT NULL REFERENCES hindsight.hindsight_claim(hindsight_id),
    source_tier TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_ref TEXT NOT NULL,
    event_time TIMESTAMPTZ,
    retrieved_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    freshness_at TIMESTAMPTZ,
    summary TEXT NOT NULL,
    reliability_score NUMERIC(5,2) DEFAULT 50,
    payload JSONB DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS hindsight.hindsight_artifact (
    artifact_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hindsight_id UUID NOT NULL REFERENCES hindsight.hindsight_claim(hindsight_id),
    artifact_type TEXT NOT NULL,
    artifact_ref TEXT NOT NULL,
    producer_role TEXT NOT NULL,
    tool_name TEXT,
    run_id TEXT,
    code_ref TEXT,
    inputs_hash TEXT,
    params JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS hindsight.hindsight_score (
    score_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hindsight_id UUID NOT NULL REFERENCES hindsight.hindsight_claim(hindsight_id),
    score_kind TEXT NOT NULL,
    score_date DATE NOT NULL DEFAULT CURRENT_DATE,
    method TEXT NOT NULL,
    total_score NUMERIC(6,2) NOT NULL,
    confidence NUMERIC(5,2) DEFAULT 50,
    component_scores JSONB NOT NULL DEFAULT '{}'::jsonb,
    evidence_ids JSONB DEFAULT '[]'::jsonb,
    valid_until DATE,
    decay_half_life_days INTEGER,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS hindsight.hindsight_decision (
    decision_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hindsight_id UUID NOT NULL REFERENCES hindsight.hindsight_claim(hindsight_id),
    legacy_decision_id TEXT,
    action TEXT NOT NULL,
    decision_status TEXT NOT NULL DEFAULT 'proposed',
    recommendation TEXT,
    planned_price NUMERIC(14,4),
    planned_shares INTEGER,
    entry_trigger TEXT,
    stop_loss_price NUMERIC(14,4),
    take_profit_price NUMERIC(14,4),
    holding_period_days INTEGER,
    position_hint JSONB DEFAULT '{}'::jsonb,
    risk_conditions JSONB NOT NULL DEFAULT '[]'::jsonb,
    human_confirmed_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS hindsight.hindsight_validation (
    validation_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hindsight_id UUID NOT NULL REFERENCES hindsight.hindsight_claim(hindsight_id),
    decision_id UUID REFERENCES hindsight.hindsight_decision(decision_id),
    validation_type TEXT NOT NULL,
    validator_role TEXT NOT NULL,
    tool_name TEXT,
    result_status TEXT NOT NULL,
    metrics JSONB DEFAULT '{}'::jsonb,
    verified_score_delta NUMERIC(6,2) DEFAULT 0,
    report_ref TEXT,
    notes TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS hindsight.hindsight_trade_link (
    hindsight_id UUID NOT NULL REFERENCES hindsight.hindsight_claim(hindsight_id),
    decision_id UUID REFERENCES hindsight.hindsight_decision(decision_id),
    trade_record_id UUID,
    legacy_trade_ref TEXT,
    live_pool_session_id TEXT,
    ts_code VARCHAR(12) NOT NULL,
    linked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (hindsight_id, ts_code, linked_at)
);

CREATE TABLE IF NOT EXISTS hindsight.hindsight_task (
    task_id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    hindsight_id UUID NOT NULL REFERENCES hindsight.hindsight_claim(hindsight_id),
    source_type TEXT NOT NULL,
    source_ref TEXT,
    trigger_reason TEXT NOT NULL,
    stage_from TEXT NOT NULL DEFAULT 'S7',
    stage_to TEXT NOT NULL DEFAULT 'S3',
    assignee_role TEXT NOT NULL,
    task_status TEXT NOT NULL DEFAULT 'open',
    command_hint TEXT,
    acceptance_check TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    closed_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS hindsight.hindsight_migration_map (
    legacy_source TEXT NOT NULL,
    legacy_id TEXT NOT NULL,
    hindsight_id UUID NOT NULL REFERENCES hindsight.hindsight_claim(hindsight_id),
    decision_id UUID REFERENCES hindsight.hindsight_decision(decision_id),
    migrated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    payload_hash TEXT,
    PRIMARY KEY (legacy_source, legacy_id)
);

CREATE INDEX IF NOT EXISTS idx_hindsight_claim_ts_code ON hindsight.hindsight_claim(ts_code);
CREATE INDEX IF NOT EXISTS idx_hindsight_claim_status ON hindsight.hindsight_claim(status);
CREATE INDEX IF NOT EXISTS idx_hindsight_evidence_claim ON hindsight.hindsight_evidence(hindsight_id);
CREATE INDEX IF NOT EXISTS idx_hindsight_artifact_claim ON hindsight.hindsight_artifact(hindsight_id);
CREATE INDEX IF NOT EXISTS idx_hindsight_score_claim_kind ON hindsight.hindsight_score(hindsight_id, score_kind, score_date DESC, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_hindsight_decision_claim ON hindsight.hindsight_decision(hindsight_id);
CREATE INDEX IF NOT EXISTS idx_hindsight_decision_legacy ON hindsight.hindsight_decision(legacy_decision_id);
CREATE INDEX IF NOT EXISTS idx_hindsight_validation_claim ON hindsight.hindsight_validation(hindsight_id, validation_type, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_hindsight_task_status ON hindsight.hindsight_task(task_status, created_at DESC);

CREATE OR REPLACE VIEW hindsight.v_hindsight_latest_score AS
SELECT
    h.hindsight_id,
    h.ts_code,
    h.hypothesis,
    h.stage,
    h.status,
    artifact.total_score AS artifact_score,
    artifact.method AS artifact_method,
    artifact.created_at AS artifact_at,
    verified.total_score AS verified_score,
    verified.method AS verified_method,
    verified.created_at AS verified_at
FROM hindsight.hindsight_claim h
LEFT JOIN LATERAL (
    SELECT total_score, method, created_at
    FROM hindsight.hindsight_score s
    WHERE s.hindsight_id = h.hindsight_id
      AND s.score_kind = 'artifact'
      AND (s.valid_until IS NULL OR s.valid_until >= CURRENT_DATE)
    ORDER BY s.score_date DESC, s.created_at DESC
    LIMIT 1
) artifact ON TRUE
LEFT JOIN LATERAL (
    SELECT total_score, method, created_at
    FROM hindsight.hindsight_score s
    WHERE s.hindsight_id = h.hindsight_id
      AND s.score_kind = 'verified'
      AND (s.valid_until IS NULL OR s.valid_until >= CURRENT_DATE)
    ORDER BY s.score_date DESC, s.created_at DESC
    LIMIT 1
) verified ON TRUE;

CREATE OR REPLACE VIEW hindsight.v_hindsight_trade_gate AS
SELECT
    h.hindsight_id,
    h.ts_code,
    h.hypothesis,
    s.artifact_score,
    s.verified_score,
    CASE
        WHEN s.verified_score >= 7
         AND h.status IN ('verified', 'active')
         AND EXISTS (
             SELECT 1
             FROM hindsight.hindsight_validation v
             WHERE v.hindsight_id = h.hindsight_id
               AND v.result_status IN ('pass', 'watch')
         )
        THEN true
        ELSE false
    END AS allow_sim_buy,
    CASE
        WHEN s.verified_score IS NULL THEN 'missing_verified_score'
        WHEN s.verified_score < 7 THEN 'verified_score_below_threshold'
        WHEN h.status NOT IN ('verified', 'active') THEN 'hindsight_not_active'
        ELSE 'pass'
    END AS gate_reason
FROM hindsight.hindsight_claim h
JOIN hindsight.v_hindsight_latest_score s USING (hindsight_id);

CREATE OR REPLACE VIEW hindsight.v_legacy_decision_records AS
SELECT
    COALESCE(d.legacy_decision_id, d.decision_id::text) AS decision_id,
    d.created_at::date::text AS trade_date,
    h.ts_code,
    d.action,
    COALESCE(d.planned_price, 0)::float8 AS planned_price,
    NULL::float8 AS actual_price,
    COALESCE(d.planned_shares, 0) AS planned_shares,
    NULL::integer AS actual_shares,
    COALESCE(d.recommendation, h.hypothesis) AS reason,
    COALESCE(d.position_hint->>'strategy_type',
        CASE WHEN d.action IN ('sell', 'stop_loss', 'trailing_stop', 'profit_take') THEN d.action ELSE 'entry' END
    ) AS strategy_type,
    COALESCE(d.entry_trigger, '') AS expected_trigger,
    COALESCE((latest_outcome.metrics->>'actual_trigger'), '') AS actual_trigger,
    NULLIF(latest_outcome.metrics->>'pnl', '')::float8 AS pnl,
    NULLIF(latest_outcome.metrics->>'pnl_pct', '')::float8 AS pnl_pct,
    NULLIF(latest_outcome.metrics->>'holding_days', '')::integer AS holding_days,
    NULLIF(d.position_hint->>'expected_pnl', '')::float8 AS expected_pnl,
    NULLIF(d.position_hint->>'expected_pnl_pct', '')::float8 AS expected_pnl_pct,
    NULLIF(d.position_hint->>'expected_holding_days', '')::integer AS expected_holding_days,
    jsonb_strip_nulls(
        COALESCE(d.position_hint, '{}'::jsonb)
        || jsonb_build_object(
            'hindsight_id', h.hindsight_id::text,
            'hindsight_decision_id', d.decision_id::text,
            'artifact_score', s.artifact_score,
            'verified_score', s.verified_score,
            'source_ref', 'hindsight.v_legacy_decision_records'
        )
    ) AS metadata
FROM hindsight.hindsight_decision d
JOIN hindsight.hindsight_claim h ON h.hindsight_id = d.hindsight_id
LEFT JOIN hindsight.v_hindsight_latest_score s ON s.hindsight_id = h.hindsight_id
LEFT JOIN LATERAL (
    SELECT metrics
    FROM hindsight.hindsight_validation v
    WHERE v.decision_id = d.decision_id
      AND v.validation_type IN ('outcome', 'legacy_outcome')
    ORDER BY v.created_at DESC
    LIMIT 1
) latest_outcome ON TRUE;
