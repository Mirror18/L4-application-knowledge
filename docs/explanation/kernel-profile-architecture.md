# Kernel-Profile 统一架构原理解析 (Architecture Explanation)

> 核心洞察：将 Deep Research Agent、Coding Agent 和 多知识空间 RAG 助手做成三个烟囱系统，会造成 80% 的底层组件（检索、证据、任务、计费）重复构建。
> 本文解析 L4 为什么采用 **Kernel-Profile（平台内核 + 特化应用 Profile）模式** 实现三大应用归一化。

---

## 一、三类应用的技术同构性

表面上看，这三个产品形态差异极大：
- **Deep Research** 是长篇互联网调研报告；
- **Coding Agent** 是在代码仓库里找 bug、改代码、跑测试；
- **多知识空间 RAG** 是针对企业内部文档的准确问答。

但剥离业务表象后，其背后的技术能力链条是高度同构的：

```
                    ┌────────────────────────────────────────────────────────┐
                    │                   通用能力同构矩阵                     │
┌───────────────────┼───────────────────┬───────────────────┬────────────────┤
│ 领域维度          │ Deep Research     │ Coding Agent      │ Multi-Space RAG│
├───────────────────┼───────────────────┼───────────────────┼────────────────┤
│ 1. 知识载体       │ Web 抓取网页快照  │ Git 代码仓库文件  │ 企业 PDF / TXT │
│ 2. 检索切分       │ 网页文本分块      │ AST 语法树/代码块 │ Markdown 段落  │
│ 3. 证据溯源       │ 网页 URL + 片段   │ 文件路径 + 行号   │ 文档 ID + 切片 │
│ 4. 执行控制       │ 递归分解子问题    │ 沙箱测试纠错循环  │ 空间路由与重排 │
│ 5. 计量与追踪     │ Token/耗时/成本   │ Token/耗时/成本   │ Token/耗时/成本│
└───────────────────┴───────────────────┴───────────────────┴────────────────┘
```

---

## 二、Kernel 与 Profile 的职责边界

### 1. 通用内核（Kernel）只做四件事

1. **统一知识空间抽象（Spaces Engine）**：
   不论数据是代码、网页还是文档，都作为 `Space` 挂载，并产出规范化的 `SourceArtifact` 和 `Chunk`，提供统一的混合检索接口 `retriever.search(space_ids, query)`。
2. **证据闭环中心（Evidence Center）**：
   记录所有的证据片段 `EvidenceItem`，保证证据不可篡改，并提供 `Verifier` 验证大模型生成的结论是否真正有证据支持。
3. **统一任务流与事件总线（Task Orchestrator & Event Stream）**：
   无论什么应用，任务的生命周期都是 `pending ➔ running ➔ completed / failed`，并统一通过 SSE 向前端广播单步进度。
4. **统一计费与因果 Trace（Cost & Trace Pipeline）**：
   透传 `X-Trace-Id`，汇总 L1 网关的模型用量与美元成本。

### 2. 特化应用（Profile）只定义自身独有的业务策略

- **`ResearchAppProfile`**：
  专注于“主题分解策略”与“多章节递归综合”，通过调用抓取工具将网络内容沉淀到临时 Web 空间，并最终撰写带引用的长篇报告。
- **`CodingAppProfile`**：
  专注于“代码修改方案推演”与“测试沙箱反馈”。调用 L2 Agent 运行时在安全沙箱中执行 `pytest`，将报错回填给模型修正，直到测试通过并产出 Unified Diff。
- **`RagAppProfile`**：
  专注于“空间语义路由”（选择平台文档还是租户资料）与“带段落引用的流式对话”。

---

## 三、带来的核心收益

1. **极速扩展**：未来若要增加第四个应用（例如自动化数据分析 Agent），只需增加一个 `DataAppProfile`，直接复用底层的空间索引、证据溯源和任务状态机；
2. **一致的前端体验**：前端只需开发一套 `EvidenceDrawer`（证据抽屉）和 `CostMetrics`（成本卡片），三大应用通用；
3. **零烟囱、高可测**：核心存储、检索和 Trace 在单测中一次性验证完毕，各应用 Profile 单测仅覆盖自身推演逻辑。

---

## 四、内核能力边界与待补充清单

> 口径：本节回答「L4 内核现在能做什么、哪些是刻意留白、哪些是下一步该补的」，
> 便于评估内核是否足以支撑新应用，以及替换成熟组件时该动哪一层。
> 内核代码位于 `app_server/core/`（约 3900 行）；跨层替换方案见仓库根 `docs/layer-replacement-guide.md` §6。

### 1. 已具备的内核能力

| 内核部件 | 位置 | 能力 | 边界说明 |
|---|---|---|---|
| 知识空间 | `core/spaces/engine.py` | 空间 CRUD、文档/代码/目录入库、切块、`content_hash` 去重、`reindex`、`tenant_id`/`is_public` | 只处理纯文本；多租户仅落字段不做强制隔离 |
| 混合检索 | `core/spaces/engine.py` | pgvector HNSW（Dense）+ BM25，两路 min-max 归一化后 0.5/0.5 加权融合 | 融合权重固定；无 rerank / 查询改写 / 检索缓存 |
| 嵌入 | `core/spaces/embeddings.py` | 本地 256 维 blake2b 哈希向量（Hashing Trick），不依赖外部服务 | **非语义向量**，Dense 路实际退化为词面近似；维度被 `config.py` 强校验为 256 |
| 证据池 | `core/evidence/collector.py` | 稳定 `[n]` 编号、内存+DB 双写、原文只增不改、`render_context()` 供提示词渲染 | `render_context` 只按字符截断，无 token 预算 |
| 反幻觉校验 | `core/evidence/verifier.py` | 校验 `[n]` 是否有证据背书、代码 `path:line` 是否落在证据行号内 | **格式级校验**，不判定论断与证据是否语义蕴含 |
| 任务运行时 | `core/orchestrator/runtime.py` | 步骤生命周期、用量汇总、Trace 落盘、证据/校验门面、SSE 广播 | 通过 `TaskOrchestrator` 端口对接编排后端 |
| 任务门面与事件流 | `core/orchestrator/task_manager.py`、`event_stream.py` | 任务 CRUD、状态委托编排层、SSE 订阅与历史回放（可选 RabbitMQ 跨节点） | 单进程内存事件流，历史环形缓冲上限 500 条 |
| 存储与客户端 | `core/store/`、`clients/` | SQLAlchemy async PG（10 张表）、L1/L2/L3 契约客户端 + `MockLLMClient` | 无跨层 import，客户端协议可替换 |

**结论**：对当前三大 Profile（RAG / Deep Research / Coding）的最小 MVP，内核**够用**——入库→检索→证据→LLM→校验→引用→SSE→成本/Trace 链路闭合，且编排/模型/沙箱均为可替换端口。

### 2. 待补充（按影响排序）

> **分层归属口径**（2026-12-28 定调）：凡是「模型能力 / 窗口 / token 计数 / 重排 / 校验推理」这类**通用模型能力**放 **L1 网关**（路由、计费、限流、类型、能力元数据统一出口）；
> 凡是「哪段上下文可丢、检索权重怎么配、校验结果怎么标注」这类**应用语义策略**放 **L4 内核**。L1 不感知 Profile 内容策略，L4 不重复实现模型能力。
>
> **可替换约束**：L4 对 L1 新增能力（`context_length` / `count_tokens` / `rerank` / `embeddings`）一律「**探测 + 降级**」——探测不到就用配置或本地兜底，不得因 L1 缺端点/缺字段直接失败；详细替换兼容面见仓库根 `docs/layer-replacement-guide.md §3`。
>
> **降级必须显性（禁止静默兜底）**：任何降级/兜底分支都必须同时做三件事，缺一不可：
> ① **结构化日志**：`logging.getLogger("app_server.core...")` 输出 `warning`（首次降级）与 DEBUG（持续），字段含 `event="degrade"`、`component`、`reason`、`fallback`、`trace_id`、`task_id`；
> ② **Trace 可查**：写一条 `tracer.trace(..., kind="tool", name="degrade.<component>", status="degraded", attrs={reason, fallback})` 事件，随任务 JSONL 落盘；
> ③ **响应/结果可感知**：`VerificationReport` / 步骤 `output_payload` / 任务 `extras` 携带 `degraded: [{component, reason, fallback}]`（有 SSE 时同步发 `warning` 事件或归入 `step` 的 `output_payload.degraded`），并在前端可见。
> 同一降级原因在同一进程内**只在首次触发时打 INFO 级一次性日志**，后续降为 DEBUG，避免刷屏。

| 优先级 | 缺口 | 现状 | 建议 | 归属 |
|---|---|---|---|---|
| P1 | **嵌入不是语义向量** | 哈希向量；`embedding_dim` 硬校验 `== 256` 且与 `vector(256)` schema 绑死 | **L0** 扩 OpenAI 兼容 `POST /v1/embeddings` + 加载 embedding 模型；**L1** 新增 `/v1/embeddings` 路由、backend 模型类型 `chat\|embedding`、embedding token 计费与用量、云端 embedding（OpenAI/DashScope/Jina/Voyage 经 `openai_compat`）、`/v1/models` 带类型；**L4** 抽 `EmbeddingProvider` 端口 + `L1EmbeddingProvider`（批量分片/重试/限流），哈希实现仅作 `mock`/离线兜底；维度不再硬校验 256，按模型返回值 + pgvector 迁移 + `reindex`。**降级**：`AICODING_LLM_MODE=mock` 或 L1 embeddings 不可用时退回哈希实现（须打日志 + 任务/空间入库结果标 `embedding_provider="hash_fallback"`，且 `AICODING_ALLOW_HASH_FALLBACK` 默认关闭：生产默认直接报错，仅测试/演示显式打开） | L0 接口 / L1 路由 / L4 客户端 |
| P1 | **缺上下文预算管理** | 证据只按 `max_chars` 截断；RAG 历史固定取最近 10 条；无按模型窗口分摊；L1 `BackendConfig` 无 `context_window`/`max_output_tokens`，`/v1/models` 只返回 id | **L1（能力层）**：backend 配置 `context_window`/`max_output_tokens`，`/v1/models` 返回 `context_length`；请求前 token 估算，超窗口返回 OpenAI 标准错误 `400 context_length_exceeded`；新增 `POST /v1/count_tokens` 供调用方精确预算。**L4（策略层）**：Runtime 加 `BudgetedContext`，读 L1 窗口 → 预留输出 → 按优先级分配 system/证据/历史/当前问题；证据与历史改按 token 裁剪；用 L1 返回 `prompt_tokens` 校准估算系数。**降级**：读不到 `context_length` 时用配置 `AICODING_MODEL_CONTEXT_WINDOW`/默认值，`/v1/count_tokens` 不可用时退回本地估算（**须打日志 + 在结果 `degraded` 里标注实际用的是配置值还是估算） | L1 能力 + L4 策略 |
| P2 | **检索策略不可调** | 融合权重写死 0.5/0.5；无 reranker、无查询改写、无检索缓存 | **L4**：`SpaceEngine.search()` 接受 `SearchOptions(dense_weight, bm25_weight, top_k, filters)`（元数据过滤：`space_type`/标签/时间/`tenant_id`/路径前缀），默认行为不变；可选查询改写（走 L1 chat 生成 2–3 个改写再融合）；检索缓存（Redis，key 含空间索引版本，`reindex` 即失效）。**L1**：新增 `/v1/rerank` 路由（接 bge-reranker / Jina / Cohere 等 cross-encoder 模型），对外统一返回 `{results:[{index, relevance_score}]}`，L4 召回 `top_k×3` 后经 L1 重排截断；**降级**：L1 无 `/v1/rerank` 时不重排，直接按融合分截断（须打日志 + 在步骤 `output_payload` 标 `rerank_degraded`） | L4 编排 + L1 模型能力 |
| P2 | **校验只到格式级** | 只核验引用编号与代码行号存在性，不核验语义蕴含 | 格式校验（`[n]` 存在性、`path:line` 行号范围）**保留为必做层**；新增 `EntailmentVerifier` 端口，**`NLIVerifier` 默认开启**（经 L1 `/v1/rerank` 的 cross-encoder 打 claim-evidence 支持分，threshold 可配），`LLMEntailmentVerifier` 经 L1 chat 输出结构化 `verdict/reason` 作为可选增强；判定结果**只标注不删改**（`task_citations` 增 `claim_supported`），前端证据抽屉分「引用存在（格式）」与「论断有支持（语义）」两档；指标拆「引用正确率」与「事实正确率」；**降级**：L1 不可用/超时/无 `/v1/rerank` 时自动退回只做格式层（须打日志 + `VerificationReport` 标 `entailment_degraded=true` 并带 `reason`） | L4 端口 + L1 模型能力 |
| P3 | 多租户强制隔离 | `tenant_id` 字段存在但 API 不鉴权（当前仅 L1 做鉴权） | 属后续迭代，需另立鉴权体系时一并做 |
| P3 | 长期/会话记忆 | 只有 `chat_threads` + 最近 10 条消息，无摘要记忆 | 与 L2 的记忆能力边界对齐后再做 |
| P3 | 多模态 | `chunk_text`/`tokenize` 只处理纯文本，无 PDF/图片解析 | 属后续迭代，可接成熟解析器 |
| P3 | 第四类应用 DSL | 新增应用需代码级 `register_profile()` | BOUNDARY 已标为后续迭代 |

### 3. 替换成熟组件时该动哪里

| 部件 | 替换入口 | 注意 |
|---|---|---|
| 嵌入 | `core/spaces/embeddings.py::EmbeddingProvider`（调用 L1 `/v1/embeddings`） | 哈希实现仅作 `mock`/离线兜底；同步处理 pgvector 列维度与 `reindex` |
| 检索 | `core/spaces/engine.py::search()` + `SearchOptions` | 保持 `RetrievedChunk` 返回契约（含 `dense_score`/`bm25_score`/`score`）；rerank/改写委托 L1 `/v1/rerank` 与 `/v1/chat/completions` |
| 上下文预算 | `core/orchestrator/runtime.py::BudgetedContext` | 模型窗口与 token 计数委托 L1 `/v1/models` 与 `/v1/count_tokens` |
| 校验 | `core/evidence/verifier.py::Verifier` + `EntailmentVerifier` | 格式层必做；`NLIVerifier` 默认开启（走 L1 `/v1/rerank`），保持 `VerificationReport` 结构兼容 |
| 编排 | `core/orchestrator/port.py` + 适配器 | 换引擎只加适配器，`TaskManager`/Profile 不动 |
| 模型/计费 | `clients/l1_gateway.py`（`LLMClient` 协议，新增 embeddings/rerank/count_tokens 客户端） | 委托 L1，随 L1 一并替换 |
| 沙箱 | `apps/coding/sandbox_runner.py` | 受 `AICODING_SANDBOX_TOOL` 配置约束 |
