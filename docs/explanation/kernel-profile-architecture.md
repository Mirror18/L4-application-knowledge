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

## 四、内核能力边界与现状

> 口径：本节回答「L4 内核现在能做什么、哪些是刻意留白」；唯一详尽清单与替换入口见
> [`docs/layer-replacement-guide.md`](../../../docs/layer-replacement-guide.md) §6.3/§6.5，此处不重复全表。
> 内核代码位于 `app_server/core/`；平台鉴权与入参/出参规范化由 `api-gateway` 统一承担，
> 内部地址与配置由 Nacos 下发，L4 只保留可被 GitHub 同类项目替换的原生契约。

### 1. 已具备的内核能力（摘要）

| 内核部件 | 位置 | 能力 |
|---|---|---|
| 知识空间 | `core/spaces/engine.py` | 空间 CRUD、入库切块、`content_hash` 去重、`reindex` |
| 混合检索 | `core/spaces/engine.py` | pgvector HNSW + BM25，`SearchOptions` 可覆盖权重与启用 L1 `/v1/rerank` |
| 嵌入 | `core/spaces/embedding_provider.py` | 默认 `L1EmbeddingProvider`（L1 `/v1/embeddings`），哈希实现仅离线/mock 兜底 |
| 证据池 | `core/evidence/collector.py` | 稳定 `[n]` 编号、原文只增不改 |
| 反幻觉校验 | `core/evidence/verifier.py`、`core/evidence/entailment.py` | 格式层必做 + `NLIVerifier` 默认开启（走 L1 `/v1/rerank`），降级只标注 |
| 上下文预算 | `core/context_budget.py` | `BudgetedContext` 按窗口与优先级分配 system/证据/历史/输出预算 |
| 任务运行时 | `core/orchestrator/runtime.py` | 步骤生命周期、用量汇总、Trace、证据/校验门面、SSE 广播 |
| 存储与客户端 | `core/store/`、`clients/` | SQLAlchemy async PG、L1/L2/L3 契约客户端 + Mock |

分层归属与降级显性约束（通用模型能力归 L1、应用语义策略归 L4；降级须日志 + Trace + 结果 `degraded` 标注）以
[`docs/layer-replacement-guide.md`](../../../docs/layer-replacement-guide.md) §3/§6.5 为准。

### 2. 待补充（摘要）

| 优先级 | 缺口 | 建议 |
|---|---|---|
| P2 | 检索策略扩展 | 已有 `SearchOptions` 与 `/v1/rerank`，按 Profile 需要补查询改写与检索缓存 |
| P3 | 多租户数据过滤 | 对象级授权由网关统一口径约束，随网关策略推进 |
| P3 | 长期/会话记忆 | 与 L2 记忆能力边界对齐后再做 |
| P3 | 多模态 | 后续接成熟解析器 |

### 3. 替换成熟组件时该动哪里

| 部件 | 替换入口 | 注意 |
|---|---|---|
| 嵌入 | `core/spaces/embedding_provider.py::EmbeddingProvider`（调用 L1 `/v1/embeddings`） | 哈希实现仅作 `mock`/离线兜底；同步处理 pgvector 列维度与 `reindex` |
| 检索 | `core/spaces/engine.py::search()` + `SearchOptions` | 保持 `RetrievedChunk` 返回契约（含 `dense_score`/`bm25_score`/`score`）；rerank/改写委托 L1 `/v1/rerank` 与 `/v1/chat/completions` |
| 上下文预算 | `core/orchestrator/runtime.py::BudgetedContext` | 模型窗口与 token 计数委托 L1 `/v1/models` 与 `/v1/count_tokens` |
| 校验 | `core/evidence/verifier.py::Verifier` + `EntailmentVerifier` | 格式层必做；`NLIVerifier` 默认开启（走 L1 `/v1/rerank`），保持 `VerificationReport` 结构兼容 |
| 编排 | `core/orchestrator/port.py` + 适配器 | 换引擎只加适配器，`TaskManager`/Profile 不动 |
| 模型/计费 | `clients/l1_gateway.py`（`LLMClient` 协议，新增 embeddings/rerank/count_tokens 客户端） | 委托 L1，随 L1 一并替换 |
| 沙箱 | `apps/coding/sandbox_runner.py` | 受 `AICODING_SANDBOX_TOOL` 配置约束 |
