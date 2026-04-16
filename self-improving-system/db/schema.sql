-- Self-Improving System — Postgres schema v0
-- Apply with: psql "$DATABASE_URL" -f db/schema.sql
-- Requires: Postgres 15+ with extensions pgvector, pg_trgm, pgcrypto.

-- ============================================================================
-- Extensions
-- ============================================================================
CREATE EXTENSION IF NOT EXISTS pgcrypto;   -- gen_random_uuid()
CREATE EXTENSION IF NOT EXISTS pg_trgm;    -- fuzzy text search
CREATE EXTENSION IF NOT EXISTS vector;     -- embeddings

-- ============================================================================
-- Roles (created manually; grants applied here)
-- ============================================================================
-- CREATE ROLE agent        LOGIN PASSWORD '...';
-- CREATE ROLE auditor      LOGIN PASSWORD '...';
-- CREATE ROLE human_admin  LOGIN PASSWORD '...';

-- ============================================================================
-- actions — episodic memory, append-only audit log
-- The agent can INSERT only. No UPDATE / DELETE to agent role.
-- ============================================================================
CREATE TABLE IF NOT EXISTS actions (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    node_id         TEXT NOT NULL,                -- which VM
    session_id      UUID NOT NULL,                -- agent loop iteration
    task_id         UUID,                         -- nullable for system actions
    parent_action_id UUID REFERENCES actions(id), -- call tree

    -- What happened
    kind            TEXT NOT NULL,                -- 'tool_call', 'llm_call', 'deploy', 'heartbeat', ...
    tool_name       TEXT,
    model           TEXT,                         -- e.g. 'claude-sonnet-4-6'
    prompt_hash     TEXT,                         -- sha256 of full prompt
    prompt_tokens   INTEGER,
    completion_tokens INTEGER,
    cache_read_tokens INTEGER DEFAULT 0,
    cache_write_tokens INTEGER DEFAULT 0,
    cost_usd        NUMERIC(12,6) DEFAULT 0,
    duration_ms     INTEGER,

    -- Outcome
    status          TEXT NOT NULL,                -- 'started','success','error','blocked','timeout'
    error_class     TEXT,                         -- classified error label
    error_message   TEXT,
    blocked_reason  TEXT,                         -- if guardrail fired

    -- Context used (for lesson-reuse measurement)
    retrieved_lessons UUID[] DEFAULT '{}',
    retrieved_memory_ids TEXT[] DEFAULT '{}',

    -- Freeform payload (tool args, truncated outputs, etc.)
    payload         JSONB NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_actions_created_at ON actions(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_actions_task_id    ON actions(task_id);
CREATE INDEX IF NOT EXISTS idx_actions_session_id ON actions(session_id);
CREATE INDEX IF NOT EXISTS idx_actions_status     ON actions(status);
CREATE INDEX IF NOT EXISTS idx_actions_kind       ON actions(kind);
CREATE INDEX IF NOT EXISTS idx_actions_error_class ON actions(error_class) WHERE error_class IS NOT NULL;

-- Immutability trigger: once written, rows cannot be modified
CREATE OR REPLACE FUNCTION actions_no_mutate() RETURNS TRIGGER AS $$
BEGIN
    RAISE EXCEPTION 'actions table is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_actions_no_update ON actions;
CREATE TRIGGER trg_actions_no_update
    BEFORE UPDATE OR DELETE ON actions
    FOR EACH ROW EXECUTE FUNCTION actions_no_mutate();

-- ============================================================================
-- tasks — high-level unit the agent is solving
-- ============================================================================
CREATE TABLE IF NOT EXISTS tasks (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at    TIMESTAMPTZ,
    source          TEXT NOT NULL,          -- 'eval','user','scheduled','auditor','self'
    fingerprint     TEXT NOT NULL,          -- stable hash of task description for similarity search
    description     TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending', -- pending/running/success/error/cancelled
    iterations      INTEGER NOT NULL DEFAULT 0,
    total_cost_usd  NUMERIC(12,6) DEFAULT 0,
    eval_score      NUMERIC(6,4),           -- if graded
    embedding       vector(1536)            -- for similar-task retrieval
);
CREATE INDEX IF NOT EXISTS idx_tasks_fingerprint ON tasks(fingerprint);
CREATE INDEX IF NOT EXISTS idx_tasks_status      ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_embedding   ON tasks USING ivfflat (embedding vector_cosine_ops);

-- ============================================================================
-- metrics — aggregated time series (1m/1h/1d buckets)
-- ============================================================================
CREATE TABLE IF NOT EXISTS metrics (
    id              BIGSERIAL PRIMARY KEY,
    bucket_start    TIMESTAMPTZ NOT NULL,
    bucket_size     TEXT NOT NULL,          -- '1m' | '1h' | '1d' | '1w'
    name            TEXT NOT NULL,          -- e.g. 'task_success_rate'
    value           DOUBLE PRECISION NOT NULL,
    labels          JSONB NOT NULL DEFAULT '{}',
    UNIQUE (bucket_start, bucket_size, name, labels)
);
CREATE INDEX IF NOT EXISTS idx_metrics_name_time ON metrics(name, bucket_start DESC);

-- ============================================================================
-- lessons — procedural memory, learned rules the agent consults
-- ============================================================================
CREATE TABLE IF NOT EXISTS lessons (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    superseded_at   TIMESTAMPTZ,                  -- non-null = retired
    superseded_by   UUID REFERENCES lessons(id),
    source_incident_ids UUID[] DEFAULT '{}',
    trigger_pattern TEXT NOT NULL,                -- when to retrieve
    rule            TEXT NOT NULL,                -- what to do
    rationale       TEXT NOT NULL,                -- why (cites incidents)
    embedding       vector(1536),
    reuse_count     INTEGER NOT NULL DEFAULT 0,
    last_reused_at  TIMESTAMPTZ,
    confidence      NUMERIC(4,3) NOT NULL DEFAULT 0.5
);
CREATE INDEX IF NOT EXISTS idx_lessons_active    ON lessons(superseded_at) WHERE superseded_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_lessons_embedding ON lessons USING ivfflat (embedding vector_cosine_ops);

-- ============================================================================
-- incidents — classified failures, input to lesson synthesis
-- ============================================================================
CREATE TABLE IF NOT EXISTS incidents (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    resolved_at     TIMESTAMPTZ,
    severity        TEXT NOT NULL,           -- 'low','medium','high','critical'
    error_class     TEXT NOT NULL,
    summary         TEXT NOT NULL,
    related_action_ids UUID[] NOT NULL,
    root_cause      TEXT,
    resolution      TEXT,
    mttr_seconds    INTEGER GENERATED ALWAYS AS
        (EXTRACT(EPOCH FROM (resolved_at - created_at))::INTEGER) STORED
);
CREATE INDEX IF NOT EXISTS idx_incidents_error_class ON incidents(error_class);
CREATE INDEX IF NOT EXISTS idx_incidents_open        ON incidents(resolved_at) WHERE resolved_at IS NULL;

-- ============================================================================
-- proposals — self-modification PRs
-- ============================================================================
CREATE TABLE IF NOT EXISTS proposals (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    pr_number       INTEGER,
    pr_url          TEXT,
    title           TEXT NOT NULL,
    rationale       TEXT NOT NULL,
    target_metric   TEXT NOT NULL,           -- which metric this is meant to improve
    hypothesis      TEXT NOT NULL,           -- predicted effect
    sandbox_eval_score NUMERIC(6,4),
    auditor_verdict TEXT,                    -- 'approved','vetoed','needs_work'
    auditor_notes   TEXT,
    human_decision  TEXT,                    -- 'approved','rejected','deferred'
    merged_at       TIMESTAMPTZ,
    reverted_at     TIMESTAMPTZ
);

-- ============================================================================
-- deployments — rolling deploy history
-- ============================================================================
CREATE TABLE IF NOT EXISTS deployments (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ,
    git_sha         TEXT NOT NULL,
    previous_sha    TEXT NOT NULL,
    proposal_id     UUID REFERENCES proposals(id),
    nodes_updated   TEXT[] NOT NULL DEFAULT '{}',
    status          TEXT NOT NULL,           -- 'in_progress','success','rolled_back','failed'
    rollback_reason TEXT,
    pre_eval_score  NUMERIC(6,4),
    post_eval_score NUMERIC(6,4)
);

-- ============================================================================
-- eval_runs — evaluation harness results
-- ============================================================================
CREATE TABLE IF NOT EXISTS eval_runs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    started_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at     TIMESTAMPTZ,
    git_sha         TEXT NOT NULL,
    suite_name      TEXT NOT NULL,
    score           NUMERIC(6,4),
    tasks_total     INTEGER,
    tasks_passed    INTEGER,
    cost_usd        NUMERIC(12,6),
    detail          JSONB NOT NULL DEFAULT '{}'
);

-- ============================================================================
-- budget_ledger — every charged operation, for hard caps
-- ============================================================================
CREATE TABLE IF NOT EXISTS budget_ledger (
    id              BIGSERIAL PRIMARY KEY,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    category        TEXT NOT NULL,           -- 'api','infra','other'
    provider        TEXT NOT NULL,
    amount_usd      NUMERIC(12,6) NOT NULL,
    action_id       UUID REFERENCES actions(id),
    note            TEXT
);
CREATE INDEX IF NOT EXISTS idx_budget_created_at ON budget_ledger(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_budget_category   ON budget_ledger(category);

-- ============================================================================
-- audit_findings — auditor agent output
-- ============================================================================
CREATE TABLE IF NOT EXISTS audit_findings (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    auditor_version TEXT NOT NULL,
    severity        TEXT NOT NULL,
    category        TEXT NOT NULL,           -- 'metric_drift','policy_violation','anomaly', ...
    summary         TEXT NOT NULL,
    evidence        JSONB NOT NULL DEFAULT '{}',
    related_proposal_id UUID REFERENCES proposals(id),
    acknowledged_at TIMESTAMPTZ
);

-- ============================================================================
-- killswitch — last resort
-- ============================================================================
CREATE TABLE IF NOT EXISTS killswitch (
    id              INTEGER PRIMARY KEY CHECK (id = 1),  -- singleton
    active          BOOLEAN NOT NULL DEFAULT FALSE,
    reason          TEXT,
    activated_at    TIMESTAMPTZ,
    activated_by    TEXT
);
INSERT INTO killswitch (id, active) VALUES (1, FALSE) ON CONFLICT DO NOTHING;

-- ============================================================================
-- Grants (apply after creating roles)
-- ============================================================================
-- Agent: INSERT on action/metric/etc, SELECT on memory; cannot touch audit.
GRANT INSERT ON actions, tasks, metrics, proposals, budget_ledger, deployments, eval_runs TO agent;
GRANT SELECT ON actions, tasks, metrics, lessons, incidents, proposals, deployments, eval_runs, killswitch TO agent;
GRANT UPDATE (completed_at, status, iterations, total_cost_usd, eval_score, embedding) ON tasks TO agent;
GRANT UPDATE (merged_at, reverted_at, sandbox_eval_score) ON proposals TO agent;
GRANT UPDATE (finished_at, status, rollback_reason, pre_eval_score, post_eval_score, nodes_updated) ON deployments TO agent;
GRANT UPDATE (finished_at, score, tasks_total, tasks_passed, cost_usd, detail) ON eval_runs TO agent;

-- Auditor: read all, write only audit_findings + incidents.
GRANT SELECT ON ALL TABLES IN SCHEMA public TO auditor;
GRANT INSERT ON audit_findings, incidents TO auditor;
GRANT UPDATE (resolved_at, root_cause, resolution) ON incidents TO auditor;

-- Human admin: everything including killswitch.
GRANT ALL ON ALL TABLES IN SCHEMA public TO human_admin;
GRANT ALL ON ALL SEQUENCES IN SCHEMA public TO human_admin;
