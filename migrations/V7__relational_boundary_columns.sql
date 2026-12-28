-- L4 关系化补全：为边界字段提供强类型列（kind/keywords/任务参数/步骤参数方向/降级明细）

-- 1. 空间关键词（原 config.keywords）
ALTER TABLE l4.spaces ADD COLUMN IF NOT EXISTS keywords VARCHAR(512);

-- 2. 资产与切片类型标记（原 metadata.kind）
ALTER TABLE l4.source_artifacts ADD COLUMN IF NOT EXISTS kind VARCHAR(32) NOT NULL DEFAULT 'document';
ALTER TABLE l4.chunks ADD COLUMN IF NOT EXISTS kind VARCHAR(32) NOT NULL DEFAULT 'document';

-- 3. 任务级扩展参数（原 input_params 剩余键值）
CREATE TABLE IF NOT EXISTS l4.task_params (
    task_id VARCHAR(64) NOT NULL REFERENCES l4.tasks(id) ON DELETE CASCADE,
    param_key VARCHAR(128) NOT NULL,
    param_type VARCHAR(16) NOT NULL DEFAULT 'string',
    param_value TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (task_id, param_key)
);

-- 4. 任务降级明细（原 degraded 数组）
CREATE TABLE IF NOT EXISTS l4.task_degradations (
    id BIGSERIAL PRIMARY KEY,
    task_id VARCHAR(64) NOT NULL REFERENCES l4.tasks(id) ON DELETE CASCADE,
    seq INT NOT NULL DEFAULT 0,
    component VARCHAR(64) NOT NULL,
    reason VARCHAR(256) NOT NULL DEFAULT '',
    fallback VARCHAR(64) NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT uq_task_degradation UNIQUE (task_id, seq)
);

-- 4b. 引用语义校验原因
ALTER TABLE l4.task_citations ADD COLUMN IF NOT EXISTS entailment_reason TEXT;

-- 5. 步骤参数区分输入/输出方向
ALTER TABLE l4.task_step_arguments ADD COLUMN IF NOT EXISTS direction VARCHAR(8) NOT NULL DEFAULT 'input';
ALTER TABLE l4.task_step_arguments DROP CONSTRAINT IF EXISTS uq_step_arg;
ALTER TABLE l4.task_step_arguments ADD CONSTRAINT uq_step_arg UNIQUE (step_id, direction, arg_name);
