-- V4：单条引用的语义判定明细（verdict/score/reason）
ALTER TABLE l4.task_citations
    ADD COLUMN IF NOT EXISTS entailment JSONB;
