-- V3：语义校验结果（论断是否被证据支持）——只标注不删改
ALTER TABLE l4.task_citations
    ADD COLUMN IF NOT EXISTS claim_supported BOOLEAN;

ALTER TABLE l4.tasks
    ADD COLUMN IF NOT EXISTS degraded JSONB NOT NULL DEFAULT '[]'::jsonb;
