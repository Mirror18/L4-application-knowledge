-- L4 应用与知识层 schema（Flyway 管理；向量列使用 pgvector public.vector）
CREATE TABLE IF NOT EXISTS l4.spaces (
    id VARCHAR(64) PRIMARY KEY,
    name VARCHAR(128) NOT NULL,
    space_type VARCHAR(32) NOT NULL,
    description TEXT,
    tenant_id VARCHAR(64) NOT NULL DEFAULT 'default',
    is_public BOOLEAN NOT NULL DEFAULT FALSE,
    config JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_spaces_tenant_type ON l4.spaces(tenant_id, space_type);

CREATE TABLE IF NOT EXISTS l4.source_artifacts (
    id VARCHAR(64) PRIMARY KEY,
    space_id VARCHAR(64) NOT NULL REFERENCES l4.spaces(id) ON DELETE CASCADE,
    uri VARCHAR(1024) NOT NULL,
    title VARCHAR(512),
    content_hash VARCHAR(64) NOT NULL,
    raw_content TEXT,
    file_size_bytes INTEGER NOT NULL DEFAULT 0,
    status VARCHAR(32) NOT NULL DEFAULT 'indexed',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_artifacts_space_uri ON l4.source_artifacts(space_id, uri);

CREATE TABLE IF NOT EXISTS l4.chunks (
    id VARCHAR(64) PRIMARY KEY,
    space_id VARCHAR(64) NOT NULL REFERENCES l4.spaces(id) ON DELETE CASCADE,
    artifact_id VARCHAR(64) NOT NULL REFERENCES l4.source_artifacts(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    token_count INTEGER NOT NULL DEFAULT 0,
    line_start INTEGER,
    line_end INTEGER,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding public.vector(256) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_chunks_space_artifact ON l4.chunks(space_id, artifact_id);
CREATE INDEX IF NOT EXISTS idx_chunks_embedding_hnsw ON l4.chunks
    USING hnsw (embedding public.vector_cosine_ops);

CREATE TABLE IF NOT EXISTS l4.evidences (
    id VARCHAR(64) PRIMARY KEY,
    space_id VARCHAR(64) REFERENCES l4.spaces(id) ON DELETE SET NULL,
    artifact_id VARCHAR(64) REFERENCES l4.source_artifacts(id) ON DELETE SET NULL,
    chunk_id VARCHAR(64) REFERENCES l4.chunks(id) ON DELETE SET NULL,
    source_type VARCHAR(32) NOT NULL,
    uri VARCHAR(1024) NOT NULL,
    title VARCHAR(512) NOT NULL,
    line_start INTEGER,
    line_end INTEGER,
    snippet TEXT NOT NULL,
    confidence DOUBLE PRECISION NOT NULL DEFAULT 1.0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_evidences_uri ON l4.evidences(uri);

CREATE TABLE IF NOT EXISTS l4.tasks (
    id VARCHAR(64) PRIMARY KEY,
    app_type VARCHAR(32) NOT NULL,
    title VARCHAR(256) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    input_params JSONB NOT NULL DEFAULT '{}'::jsonb,
    output_result TEXT,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    total_cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    trace_id VARCHAR(64) NOT NULL,
    span_id VARCHAR(64),
    l3_run_id VARCHAR(64),
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_tasks_app_status ON l4.tasks(app_type, status);
CREATE INDEX IF NOT EXISTS idx_tasks_trace ON l4.tasks(trace_id);

CREATE TABLE IF NOT EXISTS l4.task_steps (
    id VARCHAR(64) PRIMARY KEY,
    task_id VARCHAR(64) NOT NULL REFERENCES l4.tasks(id) ON DELETE CASCADE,
    parent_step_id VARCHAR(64),
    step_index INTEGER NOT NULL,
    step_name VARCHAR(128) NOT NULL,
    step_type VARCHAR(32) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'running',
    input_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    output_payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_task_steps_order ON l4.task_steps(task_id, step_index);

CREATE TABLE IF NOT EXISTS l4.task_citations (
    id VARCHAR(64) PRIMARY KEY,
    task_id VARCHAR(64) NOT NULL REFERENCES l4.tasks(id) ON DELETE CASCADE,
    evidence_id VARCHAR(64) NOT NULL REFERENCES l4.evidences(id) ON DELETE CASCADE,
    citation_index INTEGER NOT NULL,
    claim_text TEXT,
    is_verified BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_task_citation_idx UNIQUE (task_id, citation_index)
);

CREATE TABLE IF NOT EXISTS l4.diff_patches (
    id VARCHAR(64) PRIMARY KEY,
    task_id VARCHAR(64) NOT NULL REFERENCES l4.tasks(id) ON DELETE CASCADE,
    step_id VARCHAR(64),
    file_path VARCHAR(1024) NOT NULL,
    original_code_snippet TEXT,
    modified_code_snippet TEXT,
    unified_diff TEXT NOT NULL,
    sandbox_status VARCHAR(32) NOT NULL DEFAULT 'pending',
    sandbox_output TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0,
    review_status VARCHAR(32) NOT NULL DEFAULT 'pending',
    reviewer_comment TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_patches_task_file ON l4.diff_patches(task_id, file_path);

CREATE TABLE IF NOT EXISTS l4.chat_threads (
    id VARCHAR(64) PRIMARY KEY,
    title VARCHAR(256) NOT NULL,
    selected_space_ids JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS l4.chat_messages (
    id VARCHAR(64) PRIMARY KEY,
    thread_id VARCHAR(64) NOT NULL REFERENCES l4.chat_threads(id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL,
    content TEXT NOT NULL,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    cost_usd NUMERIC(10, 6) NOT NULL DEFAULT 0,
    trace_id VARCHAR(64),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_thread ON l4.chat_messages(thread_id, created_at);
