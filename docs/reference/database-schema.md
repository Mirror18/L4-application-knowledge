# L4 应用与知识层 · 数据库设计（PostgreSQL schema `l4` + pgvector）

> 事实清单，DDL 真相源为 `migrations/V1–V7`（Flyway 管理）；运行库核对日期：2026-12-29
> （16 张表、0 个 `jsonb` 列）。
> 共用 PostgreSQL 库 `aicoding`，本层独占 schema `l4`；扩展 `vector` 安装在 `public`。

## 1. 概览

| 项 | 值 |
|---|---|
| 数据库 | PostgreSQL 17 + `pgvector`，共享库 `aicoding`，schema `l4` |
| ORM/驱动 | SQLAlchemy 2.0 Async + `asyncpg`，`connect_args.server_settings.search_path=l4, public` |
| 迁移 | Flyway `flyway-l4`（`AICODING_L4_DATABASE_URL`；历史表 `l4.flyway_schema_history`）；`scripts/db-migrate.sh` 统一执行 |
| 表数 | 16 张（见 §2） |
| 向量 | `l4.chunks.embedding public.vector`：维度随 `embedding_dim` 配置（默认 256，V2 起不再与 `vector(256)` 绑死；V2 已 DROP 旧 HNSW 索引，当前无 HNSW 索引，固定维度后需按需手工创建） |

## 2. 表与职责

| 表 | 职责 |
|---|---|
| `spaces` | 知识空间：基础信息 + 平铺检索配置（`embedding_model`、`embedding_dim`、`rerank_enabled`、`rerank_model`、`retrieval_top_k`、`chunk_size`、`chunk_overlap`、`dense_weight`、`bm25_weight`、`keywords`） |
| `source_artifacts` | 原始资产（文件/网页快照/代码）：`content_hash`、`raw_content`、`mime_type`、`source_url`、`author`、`char_count`、`kind`、`status` |
| `chunks` | 切片：`content`、`token_count`、`line_start/line_end`、`embedding`（pgvector `vector`）、`section_title`、`chunk_strategy`、`prev_chunk_id`/`next_chunk_id`、`kind` |
| `evidences` | 证据池（不可篡改原文快照）：`source_type`、`uri`、`title`、`line_start/line_end`、`snippet`、`confidence` |
| `tasks` | 统一任务表：`app_type`、`status`、`output_result`、用量/成本/耗时、`trace_id`/`span_id`/`l3_run_id`、平铺输入（`query`、`target_space_id`、`task_mode`、`max_depth`）与降级标记（`is_degraded`、`degraded_reason`、`degraded_at`） |
| `task_params` | 任务级扩展参数键值表（替代 `input_params` JSONB，主键 `(task_id, param_key)`） |
| `task_degradations` | 任务降级明细（`seq`、`component`、`reason`、`fallback`） |
| `task_steps` | 任务步骤：状态、token/成本/耗时、`action_target`、`action_result` |
| `task_step_arguments` | 步骤参数键值表（`direction`=input/output、`arg_name`、`arg_type`、`arg_value`） |
| `task_citations` | 引用明细：`citation_index`、`claim_text`、`is_verified`、`claim_supported`、`entailment_score`、`verifier_model`、`entailment_label`、`entailment_reason` |
| `diff_patches` | Coding 补丁与审查：`unified_diff`、`sandbox_status`/`sandbox_output`、`review_status`、`reviewer_comment` |
| `chat_threads` | RAG 会话线程（`id`、`title`、`created_at`） |
| `chat_thread_spaces` | 会话 ↔ 空间多对多关联（替代 `selected_space_ids` JSONB） |
| `chat_messages` | 会话消息（`role`、`content`、`tokens_used`、`cost_usd`、`trace_id`） |
| `chat_feedbacks` | 用户点赞/点踩与人工纠错（`rating`、`feedback_category`、`human_corrected_text`） |
| `space_stats_daily` | 空间健康度日统计（`stat_date`、`query_count`、`citation_count`、`avg_dense_score`、`avg_rerank_score`、`hit_rate`） |

## 3. 迁移与关系化

- **V1**：初始 10 表（`spaces`/`source_artifacts`/`chunks`/`evidences`/`tasks`/`task_steps`/`task_citations`/`diff_patches`/`chat_threads`/`chat_messages`）。
- **V2**：向量维度随 embedding 模型可配——移除 `vector(256)` 固定维度与旧 HNSW 索引（`embedding` 仍为 `vector` 类型）。
- **V3/V4**：引用语义校验列（`claim_supported`；随后 V5 把 `entailment` JSONB 平铺为列）。
- **V5**：全面移除 JSONB：`spaces` 平铺检索配置；`source_artifacts` / `chunks` 平铺元数据；`chat_threads.selected_space_ids` 改关联表 `chat_thread_spaces`；`tasks` 平铺查询/降级列。
- **V6**：新增 `chat_feedbacks`、`space_stats_daily`。
- **V7**：关系化补全——`spaces.keywords`、`source_artifacts.kind`/`chunks.kind`、`task_params`、`task_degradations`、`task_step_arguments.direction`、`task_citations.entailment_reason`。

- 对外 `SpaceRead.config` / `TaskRead.input_params` 等字段在仓储层由平铺列与子表聚合回原 dict 形状（单一口径在 DB，兼容只在边界）。
- 向量检索：`ArtifactRepository.search_chunks` 用 pgvector 距离运算符 `embedding <=> query_vector`（余弦距离）在数据库侧计算，再与 BM25 归一化融合。
- 不再使用 SQLite 或内存库：测试使用真实 PostgreSQL `l4_test` schema。

## 4. 索引

`idx_spaces_tenant_type`、`idx_artifacts_space_uri`、`idx_chunks_space_artifact`、`idx_evidences_uri`、
`idx_tasks_app_status`、`idx_tasks_trace`、`idx_task_steps_order`、`idx_patches_task_file`、
`idx_chat_messages_thread`、`idx_thread_spaces_space`、`idx_chat_feedbacks_msg`、`idx_space_stats_date`；
唯一约束 `uq_task_citation_idx(task_id, citation_index)`、`uq_task_degradation(task_id, seq)`、
`uq_step_arg(step_id, direction, arg_name)`。
（V2 起 `idx_chunks_embedding_hnsw` 已删除，当前无向量索引；固定 embedding 维度后可按需手工创建：
`CREATE INDEX ... ON l4.chunks USING hnsw (embedding vector_cosine_ops)`。迁移注释提到的 `scripts/l4-embedding-index.sh` 并不存在。）

## 5. 迁移与运维

- 扩展初始化：`scripts/postgres-init.sql` 执行 `CREATE EXTENSION IF NOT EXISTS vector SCHEMA public`。
- 新建/变更 schema 只能通过 `migrations/` 新增 Flyway versioned SQL。
- `Database.init()` 只校验必需表存在，不执行 DDL；未迁移时提示 `./scripts/db-migrate.sh`。
- RabbitMQ：L4 任务 SSE 事件通过 `aicoding.events` 主题交换机广播（`l4.task` 路由键），
  每个节点使用独占队列接收并注入本地 `EventStream`。
