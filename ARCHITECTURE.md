# L4 应用与知识层 · 架构设计规范

> 本文是 **L4 应用与知识层（L4-application-knowledge）的核心系统架构规范**。
> 本层面向业务端到端应用，采用 **Kernel-Profile（平台内核 + 三大特化应用 Profile）架构**，统一支撑 **Deep Research Agent**、**Coding Agent** 和 **多知识空间 RAG 助手**。
> 系统层间契约严格遵照父仓库 `docs/integration.md`，复用 L1 模型网关、L2 Agent 运行时与 L3 工作流编排引擎。

---

## 1. 业务目标与系统上下文

L4 在整个 AICoding 分层体系中处于面向最终用户/浏览器的顶层入口：

```
                    ┌────────────────────────────────────────────────────────┐
                    │               统一前端工作台 (Vue 3 / Vite :8080)       │
                    │  - Research 报告视图  - Coding Diff 评审  - RAG 空间问答 │
                    │  - 统一证据抽屉 (Citation Drawer) - 耗时/成本实时看板      │
                    └───────────────────────────┬────────────────────────────┘
                                                │ HTTP / SSE (:8400)
                                                ▼
┌─────────────────────────────────────────────────────────────────────────────────────────────┐
│ L4 API 接入层 (FastAPI :8400)                                                                │
│   ├── /v1/spaces       知识空间管理 (文档库 / 代码仓库 / Web快照)                             │
│   ├── /v1/tasks        统一任务生命周期 (创建/执行/取消/状态查询/SSE事件流)                    │
│   ├── /v1/research     Deep Research 专有接口                                               │
│   ├── /v1/coding       Coding Agent 专有接口 (Diff 审查、人工审批)                          │
│   └── /v1/rag          RAG 专有接口 (空间选择、问答对话)                                     │
├─────────────────────────────────────────────────────────────────────────────────────────────┤
│ 三大应用特化层 (App Profiles)                                                                │
│   ├── Deep Research Profile   子问题拆解 ➔ 搜索抓取 ➔ 证据交叉验证 ➔ 结构化长报告            │
│   ├── Coding Agent Profile    代码符号检索 ➔ 修改方案推演 ➔ 沙箱测试反馈闭环 ➔ Git Diff 审查 │
│   └── Multi-Space RAG Profile 空间语义路由 ➔ 混合检索(Dense+BM25) ➔ Rerank ➔ 结构化引用回答 │
├─────────────────────────────────────────────────────────────────────────────────────────────┤
│ 通用核心内核 (Core Kernel)                                                                   │
│   ├── spaces/        知识空间引擎 (Document / Codebase / WebSnapshot 统一抽象)              │
│   ├── evidence/      证据凭据引擎 (Evidence 实体、不可篡改原文快照、反幻觉校验 Verifier)     │
│   ├── orchestrator/  任务调度与事件引擎 (Task State Machine、SSE 流式通道)                  │
│   └── store/         持久化层 (SQLAlchemy 2.0 Async + SQLite/PostgreSQL 双引擎)             │
├─────────────────────────────────────────────────────────────────────────────────────────────┤
│ 下层集成与基础设施 (Integrations & Infra)                                                    │
│   ├── gateway_client.py  对接 L1 (:8100) - OpenAI 兼容协议、模型路由、Token/成本计费统计    │
│   ├── agent_client.py    对接 L2 (:8200) - 工具执行、测试沙箱运行（本地沙箱仅离线降级）              │
│   ├── workflow_client.py 对接 L3 (:8300) - 长任务编排、状态机持久化与审批挂起（客户端就绪）                │
│   └── trace.py           全链路追踪 - 传入并透传 X-Trace-Id，写入 JSONL                      │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. 代码架构设计（Code Architecture）

> **任务编排归属（当前实现）**：任务状态机、持久化、审批挂起与恢复统一由 **L3 工作流引擎**负责；
> L4 通过注册 `wf_l4_task` / `wf_l4_task_approval` 工作流并接收 L3 的 HTTP 工具回调
> （`/internal/orchestration/tasks/{execute,finalize}`）执行 Profile、落库应用数据与推送 SSE。
> L4 不再维护任务状态迁移矩阵；Coding 测试沙箱统一委托 **L2 `test_runner` MCP 工具**。

### 2.1 设计哲学：Kernel-Profile 架构

三大应用表面形态各异，但在系统能力上具有高度同构性：
1. **统一上下文（Space）**：无论是网页抓取内容、Git 代码仓库、还是企业文档集，在底层都是多模态文本分块与向量/倒排检索空间；
2. **统一证据溯源（Evidence & Citation）**：无论是网页 URL、代码行号范围（`src/app.py:12-25`），还是文档切片，统一抽象为不可篡改的 `Evidence` 对象并在前端可交互式追溯，根除大模型幻觉；
3. **统一运行时编排与状态流（Runtime & SSE）**：复用 L1 网关做计费和模型调度、L2 Agent 执行具体动作、L3 工作流编排长流程，并通过 SSE 实时推送子步骤状态、Token 与成本。

### 2.2 模块划分与依赖拓扑

```
app_server/__main__.py / cli.py          启动与服务管理入口
        │
        ▼
app_server/api/                          HTTP & SSE 协议层 (FastAPI :8400)
  ├── app.py                             FastAPI 工厂、CORS 中间件、异常过滤、GET /healthz
  ├── routes_spaces.py                   知识空间创建/列出/上传索引
  ├── routes_tasks.py                    任务提交、状态轮询与 SSE 事件推送 (/events)
  ├── routes_research.py                 Deep Research 触发与报告导出
  ├── routes_coding.py                   Coding Agent 任务下发、Diff 预览与审批
  └── routes_rag.py                      Multi-Space RAG 对话问答
        │
        ▼
app_server/apps/                         三大特化应用 Profiles
  ├── base.py                            BaseAppProfile 统一生命周期抽象
  ├── research/                          Deep Research 实现
  │     ├── planner.py                   子问题分解 (Sub-query Planner)
  │     ├── crawler.py                   网页搜索与快照抓取
  │     └── synthesizer.py               证据交叉校验与长篇 Markdown 报告撰写
  ├── coding/                            Coding Agent 实现
  │     ├── repo_indexer.py              仓库文件树与符号分析
  │     ├── planner.py                   修改方案推演
  │     ├── patcher.py                   代码 Unified Diff 生成与应用
  │     └── sandbox_runner.py            调用 L2 沙箱执行测试并提取报错反馈
  └── rag/                               Multi-Space RAG 实现
        ├── router.py                    空间语义路由（公共空间 vs 租户空间）
        ├── generator.py                 高置信度带引用上下文组装
        └── profile.py                   多轮会话驱动
        │
        ▼
app_server/core/                         通用平台内核
  ├── spaces/                            知识空间引擎
  │     ├── base.py                      SpaceProvider 接口定义
  │     ├── doc_space.py                 文档解析、切片与向量化
  │     ├── code_space.py                代码文件树解析、AST 提取与代码切片
  │     ├── web_space.py                 抓取网页的 HTML 提取与正文快照
  │     └── retriever.py                 Dense + BM25 混合检索与重排器
  ├── evidence/                          证据与引用系统
  │     ├── manager.py                   EvidenceCollector 证据池收集器
  │     └── verifier.py                  反幻觉验证器（校验报告中引用的真实性）
  ├── orchestrator/                      任务调度与事件驱动
  │     ├── task_manager.py              任务生命周期状态机控制
  │     └── event_stream.py              SSE 实时事件广播通道
  ├── store/                             持久化基础设施
  │     ├── db.py                        SQLAlchemy 异步连接池与事务管理
  │     └── repository.py                数据仓储接口实现
  └── models/                            Pydantic 数据契约与领域实体
        ├── space.py                     KnowledgeSpace, SpaceType
        ├── evidence.py                  EvidenceItem, Citation, SourceType
        ├── task.py                      TaskRun, TaskStatus, TaskStepEvent
        └── diff.py                      DiffPatch, ReviewStatus
        │
        ▼
app_server/clients/                      下层调用适配器
  ├── l1_gateway.py                      对接 L1 (:8100) 统一模型调用与用量计费
  ├── l2_agent.py                        对接 L2 (:8200) 执行沙箱测试与特定工具
  ├── l3_workflow.py                     对接 L3 (:8300) 编排长任务 DAG
  └── trace.py                           JSONL Trace 写入与 X-Trace-Id 传播
```

---

## 3. 数据库架构设计（Database Architecture）

### 3.1 存储选型与多环境适配

为满足本地单机零外部依赖运行，同时支持腾讯云生产环境平滑扩展，采用 **双层存储体系**：
- **主关系存储**：采用 SQLAlchemy 2.0 Async。
  - 本地/默认：共享 PostgreSQL 库 `aicoding` 的 `l4` schema（`postgresql+asyncpg://aicoding:aicoding@127.0.0.1:55432/aicoding`，Flyway 管理 DDL）；
  - 可用 `AICODING_L4_DATABASE_URL` / `AICODING_L4_DB_SCHEMA` 覆盖；向量列使用 pgvector `public.vector(256)` + HNSW。
- **Dense 向量检索**：本地确定性哈希向量（Hashing Trick，`app_server/core/spaces/embeddings.py:embed_text`，blake2b 符号哈希 + L2 归一化，维度默认 256，可由 `AICODING_EMBEDDING_DIM` 配置），**直接存于 `chunks.metadata.embedding`**（SQLite/PG 通用 JSON 列），余弦相似度在内存计算；
- **Sparse 检索**：BM25 内存计算（`chunks.content`）；
- **不依赖外部向量库**：无 Chroma / LanceDB / pgvector / Qdrant，零外部 embedding 服务。

### 3.2 实体关系模型（ER 拓扑）

```
 [spaces] 知识空间 (Doc / Code / Web)
    │ 1
    │
    ├───── N ──▶ [source_artifacts] 实体文件/网页快照/代码文件
    │                     │ 1
    │                     │
    │                     └───── N ──▶ [chunks] 切片块 (供检索与向量化)
    │                                     │ 1
    │ 1                                   │
    │                                     ▼ 0..1
    └───── N ───────────────────────▶ [evidences] 证据中心 (不可篡改原文凭证)
                                          │ 1
                                          │
                                          ▼ N
                                  [task_citations] 任务报告引用明细
                                          ▲
                                          │ N
 [tasks] 任务主表 (生命周期/Token/成本) ──┤ 1
    │ 1                                   │
    ├───── N ──▶ [task_steps] 子步骤/子问题树
    │
    ├───── N ──▶ [diff_patches] (Coding 专属: 代码补丁与测试结果)
    │
    ├───── N ──▶ [chat_messages] (RAG 专属: 对话历史与多轮上下文)
    │                ▲
    │                │ 1
    └───── N ──▶ [chat_threads] (RAG 会话线程, selected_space_ids)
```

> 完整 10 张表 DDL、索引清单与字段字典见 [`docs/reference/database-schema.md`](docs/reference/database-schema.md)（DDL 真相源）。

### 3.3 核心数据表结构（DDL 摘要）

下表为速览；10 张表的完整 DDL、索引清单与字段字典以 [`docs/reference/database-schema.md`](docs/reference/database-schema.md) 为唯一真相源，
避免两处漂移。

#### (1) `spaces` 知识空间表
```sql
CREATE TABLE spaces (
    id VARCHAR(64) PRIMARY KEY,                  -- 空间唯一ID (如 sp_doc_sales, sp_repo_backend)
    name VARCHAR(128) NOT NULL,                  -- 展示名称
    space_type VARCHAR(32) NOT NULL,             -- 'document' | 'code_repo' | 'web_snapshot'
    description TEXT,                            -- 空间语义描述（用于路由判断）
    tenant_id VARCHAR(64) DEFAULT 'default',     -- 多租户标识
    is_public BOOLEAN DEFAULT FALSE,             -- 是否公共空间
    config JSONB DEFAULT '{}',                   -- 扩展配置 (如 git_url, chunk_size 等)
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_spaces_tenant_type ON spaces(tenant_id, space_type);
```

#### (2) `source_artifacts` 原始资产表
```sql
CREATE TABLE source_artifacts (
    id VARCHAR(64) PRIMARY KEY,                  -- 资产ID (art_xxx)
    space_id VARCHAR(64) NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    uri VARCHAR(1024) NOT NULL,                  -- 相对文件路径或网页 URL
    title VARCHAR(512),                          -- 标题 / 文件名
    content_hash VARCHAR(64) NOT NULL,           -- SHA-256 哈希 (用于增量变更比对)
    raw_content TEXT,                            -- 原始正文
    file_size_bytes INTEGER DEFAULT 0,
    status VARCHAR(32) DEFAULT 'indexed',        -- 'pending' | 'indexing' | 'indexed' | 'failed'
    metadata JSONB DEFAULT '{}',
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_artifacts_space_uri ON source_artifacts(space_id, uri);
```

#### (3) `chunks` 检索切片表
```sql
CREATE TABLE chunks (
    id VARCHAR(64) PRIMARY KEY,                  -- 切片ID (chk_xxx)
    space_id VARCHAR(64) NOT NULL REFERENCES spaces(id) ON DELETE CASCADE,
    artifact_id VARCHAR(64) NOT NULL REFERENCES source_artifacts(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL,                -- 顺序编号
    content TEXT NOT NULL,                       -- 文本正文 (供 BM25 与 Prompt 组装)
    token_count INTEGER NOT NULL,                -- Token 计数
    line_start INTEGER,                          -- 起始行号
    line_end INTEGER,                            -- 结束行号
    vector_id VARCHAR(128),                      -- 预留字段，当前代码未使用
    metadata JSONB DEFAULT '{}',                 -- Dense 向量存于 metadata.embedding（本地哈希向量）
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_chunks_space_artifact ON chunks(space_id, artifact_id);
```

#### (4) `evidences` 证据条目池
```sql
CREATE TABLE evidences (
    id VARCHAR(64) PRIMARY KEY,                  -- 证据ID (ev_xxx)
    space_id VARCHAR(64) REFERENCES spaces(id) ON DELETE SET NULL,
    artifact_id VARCHAR(64) REFERENCES source_artifacts(id) ON DELETE SET NULL,
    chunk_id VARCHAR(64) REFERENCES chunks(id) ON DELETE SET NULL,
    source_type VARCHAR(32) NOT NULL,            -- 'web_url' | 'code_file' | 'doc_chunk'
    uri VARCHAR(1024) NOT NULL,                  -- 展示来源
    title VARCHAR(512) NOT NULL,
    line_start INTEGER,
    line_end INTEGER,
    snippet TEXT NOT NULL,                       -- 证据原文片段 (不可篡改)
    confidence FLOAT DEFAULT 1.0,                -- 置信度
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_evidences_uri ON evidences(uri);
```

#### (5) `tasks` 统一任务表
```sql
CREATE TABLE tasks (
    id VARCHAR(64) PRIMARY KEY,                  -- 任务ID (task_xxx)
    app_type VARCHAR(32) NOT NULL,               -- 'research' | 'coding' | 'rag'
    title VARCHAR(256) NOT NULL,
    status VARCHAR(32) NOT NULL DEFAULT 'pending', -- 'pending' | 'running' | 'waiting_approval' | 'completed' | 'failed' | 'cancelled'
    input_params JSONB NOT NULL DEFAULT '{}',
    output_result TEXT,                          -- 最终 Markdown 报告或总结
    
    -- 计费、用量与 Trace 契约字段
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
CREATE INDEX idx_tasks_app_status ON tasks(app_type, status);
CREATE INDEX idx_tasks_trace ON tasks(trace_id);
```

#### (6) `task_citations` 引用明细表
```sql
CREATE TABLE task_citations (
    id VARCHAR(64) PRIMARY KEY,                  -- 引用ID (cit_xxx)
    task_id VARCHAR(64) NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    evidence_id VARCHAR(64) NOT NULL REFERENCES evidences(id) ON DELETE CASCADE,
    citation_index INTEGER NOT NULL,             -- 报告中展现的编号 (如 [1], [2])
    claim_text TEXT,                             -- 论断原句 (供反思验证)
    is_verified BOOLEAN DEFAULT TRUE,            -- 是否通过反幻觉校验
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX uq_task_citation_idx ON task_citations(task_id, citation_index);
```

#### (7) `diff_patches` 代码补丁与审查表（Coding 专属）
```sql
CREATE TABLE diff_patches (
    id VARCHAR(64) PRIMARY KEY,                  -- 补丁ID (patch_xxx)
    task_id VARCHAR(64) NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    step_id VARCHAR(64),
    file_path VARCHAR(1024) NOT NULL,
    original_code_snippet TEXT,
    modified_code_snippet TEXT,
    unified_diff TEXT NOT NULL,                  -- 标准 git diff
    sandbox_status VARCHAR(32) DEFAULT 'pending',-- 'passed' | 'failed' | 'skipped'
    sandbox_output TEXT,                         -- 测试命令运行的 stdout/stderr
    retry_count INTEGER DEFAULT 0,
    review_status VARCHAR(32) DEFAULT 'pending', -- 'pending' | 'approved' | 'rejected'
    reviewer_comment TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX idx_patches_task_file ON diff_patches(task_id, file_path);
```

---

## 4. 文档架构设计（Documentation Architecture）

文档体系采用 **Diátaxis 四象限标准**，并在根目录设立统一工程治理文档：

```
docs/
├── README.md                       # 文档导航中心（四象限索引）
│
├── tutorials/                      # 【入门教程】面向初学者从 0 到 1
│   ├── quickstart-local.md         # 5分钟本地跑通三大应用（含 Mock/直连模式）
│   └── deploy-to-tencent-cloud.md  # 腾讯云生产部署指南 (Docker Compose + 域名解析)
│
├── how-to/                         # 【实战操作指南】面向具体任务
│   ├── create-custom-space.md      # 如何导入企业私有文档并建立向量/BM25混合索引
│   ├── connect-git-repo.md         # 如何挂载代码仓库供 Coding Agent 自主检索与修改
│   ├── configure-search-engine.md  # 如何配置外部搜索后端 (SearxNG / DuckDuckGo / Tavily)
│   └── approve-code-changes.md     # 如何在前端审查 Coding Agent 的 Diff 并执行人工审批
│
├── reference/                      # 【技术参考与规范】可查阅的事实字典
│   ├── rest-api.md                 # REST API 端点全量定义 (入参/出参 Schema)
│   ├── database-schema.md          # 数据库表结构、索引与迁移规范
│   ├── sse-protocol.md             # SSE 流式事件类型契约
│   ├── evidence-schema.md          # 统一证据与 Citation 引用协议
│   └── env-variables.md            # 环境变量字典 (端口、Key、Trace路径)
│
└── explanation/                    # 【核心原理与设计哲学】深度解释与架构决策
    ├── kernel-profile-architecture.md  # 为什么三大应用共享一个内核？
    ├── hallucination-and-citation.md   # 证据闭环：不可篡改快照与反幻觉校验机制
    ├── multi-space-retrieval.md        # 多知识空间语义路由与 Dense/Sparse 混合重排机制
    ├── trace-and-cost-topology.md      # 全链路追踪拓扑与 Token/成本核算实现原理
    └── frontend-design-architecture.md # 前端设计架构：信息架构/设计系统/状态归约/组件边界
```

---

## 5. 前端交互与工作台架构（Web Architecture）

前端使用 **Vue 3 + Vite + TailwindCSS** 搭建单页工作台，运行在 `:8080`：
1. **工作台顶部应用切换器**：
   - `Deep Research`：输入研究主题 ➔ 展示子问题动态拆解树 ➔ 实时抓取流 ➔ 最终带可点击来源引用的长报告；
   - `Coding Agent`：选择代码空间/输入修复要求 ➔ 展示文件检索范围 ➔ 生成 Unified Diff 视图（支持折叠预览与完整展开） ➔ 展示沙箱测试运行结果 ➔ 提供审批“合并/拒绝”操作；
   - `Multi-Space RAG`：勾选公共知识库与私有租户空间 ➔ 混合检索问答 ➔ 段落级引用角标；
   - `空间管理`：空间 CRUD、文档导入、代码目录挂载与 Dense+BM25 检索验证。
2. **全局共享组件**：
   - `EvidenceDrawer`：点击页面任何引用徽章 `[1]`，抽屉自动滑出，展示对应的文件行号、URL、论断原文与不可篡改原文快照（支持 `Esc`/方向键导航）；
   - `CostMetrics`：顶部实时看板，显示本次任务与会话累计的 Token（Prompt/Completion）、耗时毫秒数以及按汇率折算的花费（USD/RMB）；
   - `StepTimeline`：基于 SSE 事件的实时步骤树面板，按 `parent_step_id` 还原子步骤并支持输出明细展开；
   - `TaskResultCard` / `TaskStatusBadge` / `Toast`：统一结果外壳、状态语义与提示。
3. **单一任务运行时管道**：`web/src/store.ts::TaskController` 按 `AppType` 维护独立任务会话，所有视图共享同一条 SSE 订阅（含断线降级轮询）、幂等事件归约与水合逻辑；切换 Tab 不中断后台任务，支持 `?tab=` 同步、最近任务历史回看与任务取消。完整设计规范见 [`frontend-design-architecture.md`](docs/explanation/frontend-design-architecture.md)。
