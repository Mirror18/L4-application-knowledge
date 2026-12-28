-- L4 知识库反馈闭环与空间健康度日统计表

-- 1. 用户点赞/点踩与纠错反馈表
CREATE TABLE IF NOT EXISTS l4.chat_feedbacks (
    id BIGSERIAL PRIMARY KEY,
    message_id VARCHAR(64) NOT NULL REFERENCES l4.chat_messages(id) ON DELETE CASCADE,
    thread_id VARCHAR(64) NOT NULL REFERENCES l4.chat_threads(id) ON DELETE CASCADE,
    user_id VARCHAR(128) NOT NULL,
    rating VARCHAR(16) NOT NULL, -- thumbs_up / thumbs_down
    feedback_category VARCHAR(32), -- hallucination / citation_error / incomplete / tone
    user_comment TEXT,
    human_corrected_text TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_chat_feedbacks_msg ON l4.chat_feedbacks(message_id);

-- 2. 空间健康度与热度日统计表
CREATE TABLE IF NOT EXISTS l4.space_stats_daily (
    space_id VARCHAR(64) NOT NULL REFERENCES l4.spaces(id) ON DELETE CASCADE,
    stat_date DATE NOT NULL,
    query_count INT NOT NULL DEFAULT 0,
    citation_count INT NOT NULL DEFAULT 0,
    avg_dense_score NUMERIC(4, 3) NOT NULL DEFAULT 0.0,
    avg_rerank_score NUMERIC(4, 3) NOT NULL DEFAULT 0.0,
    hit_rate NUMERIC(4, 3) NOT NULL DEFAULT 0.0,
    PRIMARY KEY (space_id, stat_date)
);
CREATE INDEX IF NOT EXISTS idx_space_stats_date ON l4.space_stats_daily(stat_date DESC);
