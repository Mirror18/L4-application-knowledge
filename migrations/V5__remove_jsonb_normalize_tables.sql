-- L4 知识应用与任务空间：全面移除 JSONB，改为常规强类型列与多对多关联表

-- 1. 知识空间 spaces：平铺配置
ALTER TABLE l4.spaces 
  DROP COLUMN IF EXISTS config,
  ADD COLUMN IF NOT EXISTS embedding_model VARCHAR(128) NOT NULL DEFAULT 'qwen3-0.6b-embedding',
  ADD COLUMN IF NOT EXISTS embedding_dim INT NOT NULL DEFAULT 1024,
  ADD COLUMN IF NOT EXISTS rerank_enabled BOOLEAN NOT NULL DEFAULT TRUE,
  ADD COLUMN IF NOT EXISTS rerank_model VARCHAR(128) NOT NULL DEFAULT 'qwen3-0.6b-rerank',
  ADD COLUMN IF NOT EXISTS retrieval_top_k INT NOT NULL DEFAULT 6,
  ADD COLUMN IF NOT EXISTS chunk_size INT NOT NULL DEFAULT 800,
  ADD COLUMN IF NOT EXISTS chunk_overlap INT NOT NULL DEFAULT 100,
  ADD COLUMN IF NOT EXISTS dense_weight NUMERIC(3,2) NOT NULL DEFAULT 0.50,
  ADD COLUMN IF NOT EXISTS bm25_weight NUMERIC(3,2) NOT NULL DEFAULT 0.50;

-- 2. 原始实体资产 source_artifacts：平铺元数据
ALTER TABLE l4.source_artifacts 
  DROP COLUMN IF EXISTS metadata,
  ADD COLUMN IF NOT EXISTS mime_type VARCHAR(64) NOT NULL DEFAULT 'text/plain',
  ADD COLUMN IF NOT EXISTS source_url VARCHAR(1024),
  ADD COLUMN IF NOT EXISTS author VARCHAR(128),
  ADD COLUMN IF NOT EXISTS char_count INT NOT NULL DEFAULT 0;

-- 3. 检索切片 chunks：平铺元数据
ALTER TABLE l4.chunks 
  DROP COLUMN IF EXISTS metadata,
  ADD COLUMN IF NOT EXISTS section_title VARCHAR(256),
  ADD COLUMN IF NOT EXISTS chunk_strategy VARCHAR(32) NOT NULL DEFAULT 'fixed_size',
  ADD COLUMN IF NOT EXISTS prev_chunk_id VARCHAR(64),
  ADD COLUMN IF NOT EXISTS next_chunk_id VARCHAR(64);

-- 4. 问答会话 chat_threads：移除 selected_space_ids JSONB，新建多对多关联表
ALTER TABLE l4.chat_threads DROP COLUMN IF EXISTS selected_space_ids;

CREATE TABLE IF NOT EXISTS l4.chat_thread_spaces (
    thread_id VARCHAR(64) NOT NULL REFERENCES l4.chat_threads(id) ON DELETE CASCADE,
    space_id VARCHAR(64) NOT NULL REFERENCES l4.spaces(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (thread_id, space_id)
);
CREATE INDEX IF NOT EXISTS idx_thread_spaces_space ON l4.chat_thread_spaces(space_id);

-- 5. 任务表 tasks：平铺输入参数与降级状态
ALTER TABLE l4.tasks 
  DROP COLUMN IF EXISTS input_params,
  DROP COLUMN IF EXISTS degraded,
  ADD COLUMN IF NOT EXISTS query TEXT NOT NULL DEFAULT '',
  ADD COLUMN IF NOT EXISTS target_space_id VARCHAR(64) REFERENCES l4.spaces(id) ON DELETE SET NULL,
  ADD COLUMN IF NOT EXISTS task_mode VARCHAR(32) NOT NULL DEFAULT 'research',
  ADD COLUMN IF NOT EXISTS max_depth INT NOT NULL DEFAULT 3,
  ADD COLUMN IF NOT EXISTS is_degraded BOOLEAN NOT NULL DEFAULT FALSE,
  ADD COLUMN IF NOT EXISTS degraded_reason VARCHAR(256),
  ADD COLUMN IF NOT EXISTS degraded_at TIMESTAMPTZ;

-- 6. 证据引用 task_citations：平铺 NLI 蕴含校验
ALTER TABLE l4.task_citations 
  DROP COLUMN IF EXISTS entailment,
  ADD COLUMN IF NOT EXISTS entailment_score NUMERIC(4,3),
  ADD COLUMN IF NOT EXISTS verifier_model VARCHAR(64),
  ADD COLUMN IF NOT EXISTS entailment_label VARCHAR(32);

-- 7. 任务步骤 task_steps：平铺目标和结果，参数结构化子表
ALTER TABLE l4.task_steps 
  DROP COLUMN IF EXISTS input_payload,
  DROP COLUMN IF EXISTS output_payload,
  ADD COLUMN IF NOT EXISTS action_target VARCHAR(256),
  ADD COLUMN IF NOT EXISTS action_result TEXT;

CREATE TABLE IF NOT EXISTS l4.task_step_arguments (
    id BIGSERIAL PRIMARY KEY,
    step_id VARCHAR(64) NOT NULL REFERENCES l4.task_steps(id) ON DELETE CASCADE,
    arg_name VARCHAR(128) NOT NULL,
    arg_type VARCHAR(32) NOT NULL DEFAULT 'string',
    arg_value TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_step_arg UNIQUE (step_id, arg_name)
);
