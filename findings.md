# 架构研究与技术发现 (Findings)

## 1. 架构取舍：Kernel-Profile 模式
- **发现**：Deep Research、Coding Agent 和 多知识空间 RAG 表面差异大，但核心都是“空间管理 + 切片检索 + 证据收集 + 状态机编排 + 成本核算”。
- **决策**：抽象出 `core/` 通用内核与三大特化 `apps/` Profile，避免三个独立的烟囱系统，大幅降低开发与长期维护成本。

## 2. 数据库设计：轻量与生产的平衡
- **发现**：单机开发如果硬依赖 PostgreSQL 和分布式向量数据库，启动和单测链路极长。
- **决策**：采用 SQLAlchemy 2.0 Async + SQLite WAL 作为本地默认引擎，同时保留 PostgreSQL 适配能力；向量检索使用本地确定性哈希向量存于 `chunks.metadata.embedding`（默认 256 维，`AICODING_EMBEDDING_DIM`）与 BM25 内存计算，**不依赖 pgvector / Chroma / LanceDB**。实体主键采用带前缀的 NanoID（`sp_`, `art_`, `chk_`, `ev_`, `task_`, `step_`, `patch_`），利于全链路排查。

## 3. 反幻觉机制：不可篡改证据池
- **发现**：大模型生成报告时容易编造来源 URL 或虚构代码行号。
- **决策**：证据必须由抓取器或切片器入库为原始 `EvidenceItem`，严禁 LLM 二次修改原文片段；输出端由 `Verifier` 比对报告内引用标号与证据池，发现未入库引用立即标注为未验证或剔除。
