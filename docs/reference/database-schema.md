# 数据库架构与 Schema 规范 (Database Reference)

> 适用版本：L4 Application Layer v1.0
> 兼容引擎：SQLite 3 (WAL 模式) / PostgreSQL 16+

---

## 一、架构设计与选型原则

1. **双引擎透明兼容**：
   - 本地轻量化模式：使用内置的 `SQLite`（开启 Write-Ahead Logging 提升并发写入能力），免除本地开发部署外部数据库的负担；
   - 生产云端模式：使用 `PostgreSQL`（配合 `asyncpg`），提供企业级并发与持久化保证。
   - 所有表结构与查询操作严格遵照 SQLAlchemy 2.0 Async 抽象。
2. **NanoID 业务前缀主键**：
   - 所有实体主键统一采用特定前缀的英文字符串（如 `sp_` 空间、`art_` 资产、`chk_` 切片、`ev_` 证据、`task_` 任务、`step_` 步骤、`patch_` 补丁），避免跨系统追踪时的歧义。
3. **证据只读保护**：
   - 证据表 `evidences` 内的 `snippet` 原文字段一旦生成便不可更新，从物理层面杜绝大模型篡改证据原文。

---

## 二、实体关系 (ER) 拓扑图

```
 ┌────────────────┐ 1
 │     spaces     ├───────────────┐
 └───────┬────────┘               │
         │ 1                      │
         ▼ N                      │
 ┌────────────────┐ 1             │
 │source_artifacts├───────┐       │
 └───────┬────────┘       │       │
         │ 1              │       │
         ▼ N              │       │
 ┌────────────────┐ 1     │       │
 │     chunks     ├───┐   │       │
 └────────────────┘   │   │       │
                      ▼ N ▼ N     ▼ N
                    ┌────────────────┐ 1
                    │   evidences    ├─────────────────────────────┐
                    └────────────────┘                             │
                                                                   ▼ N
 ┌────────────────┐ 1                                      ┌────────────────┐
 │     tasks      ├───────────────────────────────────────▶│ task_citations │
 └───────┬────────┘                                        └────────────────┘
         │ 1
         ├───────────────────────────────┬───────────────────────────────┐
         ▼ N                             ▼ N                             ▼ N
 ┌────────────────┐              ┌────────────────┐              ┌────────────────┐
 │   task_steps   │              │  diff_patches  │              │ chat_messages  │
 │ (进度与子问题) │              │  (Coding 专用) │              │  (RAG 会话)    │
 └────────────────┘              └────────────────┘              └────────────────┘
```

---

## 三、DDL 完整定义

```sql
-- 1. 知识空间定义表
CREATE TABLE IF NOT EXISTS spaces (
    id VARCHAR(64) PRIMARY KEY,                  -- sp_xxx
    name VARCHAR(128) NOT NULL,
    space_type VARCHAR(32) NOT NULL,             -- 'document' | 'code_repo' | 'web_snapshot'
    description TEXT,
    tenant_id VARCHAR(64) DEFAULT 'default',
    is_public BOOLEAN DEFAULT FALSE,
    config JSONB DEFAULT '{}',                   -- 向量分块设置、Git 仓库参数等
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_spaces_tenant_type ON spaces(tenant_id, space_type);

-- 2. 原始实体资产表
CREATE TABLE IF NOT EXISTS source_artifacts (
    id VARCHAR(64) PRIMARY KEY,                  -- art_xxx
    space_id VARCHAR(64) NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    uri VARCHAR(1024) NOT NULL,
    title VARCHAR(512),
    content_hash VARCHAR(64) NOT NULL,           -- SHA-256 哈希
    raw_content TEXT,                            -- 原始正文
    file_size_bytes INTEGER DEFAULT 0,
    status VARCHAR(32) DEFAULT 'indexed',        -- 'pending' | 'indexing' | 'indexed' | 'failed'
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_artifacts_space_uri ON source_artifacts(space_id, uri);

-- 3. 混合检索切片表
CREATE TABLE IF NOT EXISTS chunks (
    id VARCHAR(64) PRIMARY KEY,                  -- chk_xxx
    space_id VARCHAR(64) NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    artifact_id VARCHAR(64) NOT NULL REFERENCES source_artifacts(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,
    content TEXT NOT NULL,
    token_count INTEGER NOT NULL,
    line_start INTEGER,
    line_end INTEGER,
    vector_id VARCHAR(128),
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_chunks_space_artifact ON chunks(space_id, artifact_id);

-- 4. 证据条目池
CREATE TABLE IF NOT EXISTS evidences (
    id VARCHAR(64) PRIMARY KEY,                  -- ev_xxx
    space_id VARCHAR(64) REFERENCES spaces(id) ON DELETE SET NULL,
    artifact_id VARCHAR(64) REFERENCES source_artifacts(id) ON DELETE SET NULL,
    chunk_id VARCHAR(64) REFERENCES chunks(id) ON DELETE SET NULL,
    source_type VARCHAR(32) NOT NULL,            -- 'web_url' | 'code_file' | 'doc_chunk'
    uri VARCHAR(1024) NOT NULL,
    title VARCHAR(512) NOT NULL,
    line_start INTEGER,
    line_end INTEGER,
    snippet TEXT NOT NULL,                       -- 原文快照，严禁篡改
    confidence FLOAT DEFAULT 1.0,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_evidences_uri ON evidences(uri);

-- 5. 任务主表 (跨应用生命周期)
CREATE TABLE IF NOT EXISTS tasks (
    id VARCHAR(64) PRIMARY KEY,                  -- task_xxx
    app_type VARCHAR(32) NOT NULL,               -- 'research' | 'coding' | 'rag'
    title VARCHAR(256) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending', -- 'pending' | 'running' | 'waiting_approval' | 'completed' | 'failed' | 'cancelled'
    input_params JSONB NOT NULL DEFAULT '{}',
    output_result TEXT,                          -- 最终 Markdown 产出
    total_tokens INTEGER DEFAULT 0,
    input_tokens INTEGER DEFAULT 0,
    output_tokens INTEGER DEFAULT 0,
    total_cost_usd NUMERIC(10, 6) DEFAULT 0.0,
    latency_ms INTEGER DEFAULT 0,
    trace_id VARCHAR(64) NOT NULL,
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMP WITH TIME ZONE
);
CREATE INDEX IF NOT EXISTS idx_tasks_app_status ON tasks(app_type, status);
CREATE INDEX IF NOT EXISTS idx_tasks_trace ON tasks(trace_id);

-- 6. 任务步骤时序表 (SSE 进度驱动)
CREATE TABLE IF NOT EXISTS task_steps (
    id VARCHAR(64) PRIMARY KEY,                  -- step_xxx
    task_id VARCHAR(64) NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    parent_step_id VARCHAR(64),                  -- 用于树状展开 (子问题)
    step_index INTEGER NOT NULL,
    step_name VARCHAR(128) NOT NULL,
    step_type VARCHAR(32) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'running',
    input_payload JSONB DEFAULT '{}',
    output_payload JSONB DEFAULT '{}',
    tokens_used INTEGER DEFAULT 0,
    cost_usd NUMERIC(10, 6) DEFAULT 0.0,
    latency_ms INTEGER DEFAULT 0,
    started_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    finished_at TIMESTAMP WITH TIME ZONE
);
CREATE INDEX IF NOT EXISTS idx_task_steps_order ON task_steps(task_id, step_index);

-- 7. 报告引用关系表
CREATE TABLE IF NOT EXISTS task_citations (
    id VARCHAR(64) PRIMARY KEY,                  -- cit_xxx
    task_id VARCHAR(64) NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    evidence_id VARCHAR(64) NOT NULL REFERENCES evidences(id) ON DELETE CASCADE,
    citation_index INTEGER NOT NULL,             -- 报告中展现的角标 (如 1 对应 [1])
    claim_text TEXT,
    is_verified BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_task_citation_idx ON task_citations(task_id, citation_index);

-- 8. 代码补丁与审查表 (Coding Agent 专属)
CREATE TABLE IF NOT EXISTS diff_patches (
    id VARCHAR(64) PRIMARY KEY,                  -- patch_xxx
    task_id VARCHAR(64) NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    step_id VARCHAR(64),
    file_path VARCHAR(1024) NOT NULL,
    original_code_snippet TEXT,
    modified_code_snippet TEXT,
    unified_diff TEXT NOT NULL,
    sandbox_status VARCHAR(32) DEFAULT 'pending',-- 'passed' | 'failed' | 'skipped'
    sandbox_output TEXT,
    retry_count INTEGER DEFAULT 0,
    review_status VARCHAR(32) DEFAULT 'pending', -- 'pending' | 'approved' | 'rejected'
    reviewer_comment TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_patches_task_file ON diff_patches(task_id, file_path);

-- 9. 会话与消息表 (Multi-Space RAG 专属)
CREATE TABLE IF NOT EXISTS chat_threads (
    id VARCHAR(64) PRIMARY KEY,                  -- th_xxx
    title VARCHAR(256) NOT NULL,
    selected_space_ids JSONB NOT NULL DEFAULT '[]',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id VARCHAR(64) PRIMARY KEY,                  -- msg_xxx
    thread_id VARCHAR(64) NOT NULL REFERENCES chat_threads(id) ON DELETE CASCADE,
    role VARCHAR(16) NOT NULL,                   -- 'user' | 'assistant' | 'system'
    content TEXT NOT NULL,
    tokens_used INTEGER DEFAULT 0,
    cost_usd NUMERIC(10, 6) DEFAULT 0.0,
    trace_id VARCHAR(64),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_thread ON chat_messages(thread_id, created_at);
```

---

## 四、字段字典与枚举说明

| 字段 | 所属表 | 允许值 | 业务含义 |
|---|---|---|---|
| `space_type` | `spaces` | `document`, `code_repo`, `web_snapshot` | 标识知识空间的载体类别与检索分块策略 |
| `source_type` | `evidences` | `web_url`, `code_file`, `doc_chunk` | 决定前端在点击引用抽屉时展示的渲染样式与跳转逻辑 |
| `status` | `tasks` | `pending`, `running`, `waiting_approval`, `completed`, `failed`, `cancelled` | 统一状态机，驱动 SSE 推送与前端按钮交互 |
| `sandbox_status` | `diff_patches` | `pending`, `passed`, `failed`, `skipped` | L2 执行 `pytest`/语法检测的客观反馈 |
| `review_status` | `diff_patches` | `pending`, `approved`, `rejected` | 人工审核介入状态 (Human-In-The-Loop) |

---

## 五、数据库迁移与连接池配置

在 `app_server/core/store/db.py` 中统一配置连接池。针对 SQLite 开启 WAL 与外键约束：

```python
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import event

engine = create_async_engine(
    DATABASE_URL,
    echo=False,
    future=True,
    pool_pre_ping=True
)

if "sqlite" in DATABASE_URL:
    @event.listens_for(engine.sync_engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()
```
