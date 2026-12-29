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
│   └── store/         持久化层 (SQLAlchemy 2.0 Async + PostgreSQL/asyncpg，Flyway 管理)      │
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

- **主关系存储**：SQLAlchemy 2.0 Async + `asyncpg`，共享 PostgreSQL 库 `aicoding` 的 `l4` schema
  （可用 `AICODING_L4_DATABASE_URL` / `AICODING_L4_DB_SCHEMA` 覆盖；Flyway `migrations/V1–V7` 管理 DDL；
  运行库 16 张表、0 个 `jsonb` 列）。
- **向量检索**：pgvector `public.vector` 列（`l4.chunks.embedding`），维度随 `embedding_dim` 配置
  （默认 256，V2 起不再固定为 `vector(256)`，V2 已删除旧 HNSW 索引；当前无 HNSW 索引，固定维度后需按需手工创建，见 `docs/reference/database-schema.md`）；查询在数据库侧用 `<=>` 余弦距离计算并限制候选集。
- **Embedding 提供方**：默认 `L1EmbeddingProvider`（经 L1 `/v1/embeddings` 取语义向量），
  `HashEmbeddingProvider` 仅在显式允许（`AICODING_ALLOW_HASH_FALLBACK=true`）或测试/mock 时兜底。
- **Sparse 检索**：BM25 在 Python 侧对 `chunks.content` 计算，与 Dense 分数归一化融合（权重来自空间配置）。
- **不依赖外部向量库**：无 Chroma / LanceDB / Qdrant，向量存储即 pgvector。

### 3.2 实体关系模型（ER 拓扑）

```
 [spaces] 知识空间 (document / code_repo / web_snapshot)
    │ 1
    ├───── N ──▶ [source_artifacts] 文件/网页快照/代码文件
    │                     │ 1
    │                     └───── N ──▶ [chunks] 切片块（pgvector embedding）
    │                                     │ 1
    │ 1                                   ▼ 0..1
    └───── N ───────────────────────▶ [evidences] 证据池（不可篡改原文）
                                          │ 1
                                          ▼ N
                                  [task_citations] 引用明细（含语义校验列）

 [tasks] 任务主表（生命周期/Token/成本/Trace）
    ├───── N ──▶ [task_steps] 子步骤/子问题树 ──▶ [task_step_arguments] 参数键值
    ├───── N ──▶ [task_params] 任务扩展参数键值
    ├───── N ──▶ [task_degradations] 降级明细
    ├───── N ──▶ [diff_patches] 代码补丁与审查（Coding）
    ├───── N ──▶ [chat_messages] 对话消息（RAG）
    └───── N ──▶ [chat_threads] ──▶ [chat_thread_spaces] ↔ [spaces]
                                   └─────▶ [chat_feedbacks]
 [space_stats_daily] 空间健康度日统计
```

> 完整 16 张表的 DDL、索引与迁移见 [`docs/reference/database-schema.md`](docs/reference/database-schema.md)（唯一真相源）。

### 3.3 表清单（摘要）

| 域 | 表 |
|---|---|
| 知识与检索 | `spaces`、`source_artifacts`、`chunks`、`evidences` |
| 任务与步骤 | `tasks`、`task_params`、`task_degradations`、`task_steps`、`task_step_arguments`、`task_citations`、`diff_patches` |
| 会话与反馈 | `chat_threads`、`chat_thread_spaces`、`chat_messages`、`chat_feedbacks`、`space_stats_daily` |

- **关系化边界**：对外 Pydantic 模型（`SpaceRead.config`、`TaskRead.input_params`、`TaskStepEvent.input_payload` 等）
  保持原字段形状；DB 落平铺列与键值子表，仓储层负责聚合/拆分（单一口径在 DB，兼容只在边界）。
- **去 JSONB**：V5 移除了 `spaces.config`、`source_artifacts.metadata`、`chunks.metadata`、
  `chat_threads.selected_space_ids`、`tasks.input_params`/`degraded`、`task_citations.entailment`、
  `task_steps.input_payload`/`output_payload` 等 JSONB 列，改平铺列 + `task_params` / `task_degradations` /
  `task_step_arguments` / `chat_thread_spaces` 子表；V7 补齐 `keywords`、`kind`、方向与降级明细。
- **无 SQLite**：历史 SQLite / 内存库实现已移除，测试使用真实 PostgreSQL `l4_test` schema。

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
3. **单一任务运行时管道**：前端统一由仓库根 `admin/`（Vue 3 + Vite + Pinia，经 `api-gateway`）提供；工作台视图位于 `admin/src/modules/workspace/`，按 `AppType` 维护独立任务会话，所有视图共享同一条 SSE 订阅（含断线降级轮询）、幂等事件归约与水合逻辑；切换 Tab 不中断后台任务，支持最近任务历史回看与任务取消。完整设计规范见 [`frontend-design-architecture.md`](docs/explanation/frontend-design-architecture.md)。
