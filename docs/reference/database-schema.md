# L4 应用与知识层 · 数据库设计（PostgreSQL schema `l4` + pgvector）

> 事实清单，DDL 真相源为 `migrations/V1__init_schema.sql`（Flyway 管理）。
> 共用 PostgreSQL 库 `aicoding`，本层独占 schema `l4`；扩展 `vector` 安装在 `public`。
> 审查日期：2026-12-27。

## 1. 概览

| 项 | 值 |
|---|---|
| 数据库 | PostgreSQL 17 + `pgvector`，共享库 `aicoding`，schema `l4` |
| ORM/驱动 | SQLAlchemy 2.0 Async + `asyncpg`，`connect_args.server_settings.search_path=l4, public` |
| 迁移 | Flyway `flyway-l4`（`AICODING_L4_DATABASE_URL`；历史表 `l4.flyway_schema_history`） |
| 表数 | 10 张（`spaces` / `source_artifacts` / `chunks` / `evidences` / `tasks` / `task_steps` / `task_citations` / `diff_patches` / `chat_threads` / `chat_messages`） |
| 向量 | `l4.chunks.embedding public.vector(256)`，HNSW 索引 `vector_cosine_ops` |

## 2. 向量检索

- 入库：`SpaceEngine.ingest_document` 计算 256 维向量后写入 `chunks.embedding`（不再写进 `metadata` JSON）。
- 检索：`ArtifactRepository.search_chunks` 用 pgvector 距离运算符
  `embedding <=> query_vector`（余弦距离）在数据库侧计算，返回相似度 `1 - distance`；
  再与 BM25 分数归一化融合。`embedding_dim` 固定 256，与 `vector(256)` schema 对齐。
- `metadata`（ORM 属性 `extra`）为 JSONB，只存 kind/content_hash 等业务元数据；
  旧 `vector_id` 预留字段已移除。

## 3. 迁移与运维

- 扩展初始化：`scripts/postgres-init.sql` 执行 `CREATE EXTENSION IF NOT EXISTS vector SCHEMA public`。
- 新建/变更 schema 只能通过 `migrations/` 新增 Flyway versioned SQL（如 `V2__xxx.sql`）。
- `Database.init()` 只校验必需表存在，不执行 DDL；未迁移时提示 `./scripts/db-migrate.sh`。
- RabbitMQ：L4 任务 SSE 事件通过 `aicoding.events` 主题交换机广播（`l4.task` 路由键），
  每个节点使用独占队列接收并注入本地 `EventStream`。
