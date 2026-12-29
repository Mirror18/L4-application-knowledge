# L4 知识与文档中心 (Diátaxis Navigation)

本目录遵循 **Diátaxis 框架** 对 L4 应用与知识层的文档进行归类，按读者目标分为四大象限：

```
                    ┌───────────────────────────────┐
                    │            实用导向           │
                    │         (Practical)           │
    ┌───────────────┼───────────────────────────────┼───────────────┐
    │               │  教程 Tutorials               │  实操指南     │
    │               │  - quickstart-local           │  How-to       │
    │               │  - deploy-to-tencent-cloud    │  - spaces     │
    │   学 习       │                               │  - coding     │   工 作
    │  (Learning)   ├───────────────────────────────┼───────────────┤   (Work)
    │               │  原理说明                     │  参考规范     │
    │               │  Explanation                  │  Reference    │
    │               │  - kernel-profile             │  - db-schema  │
    │               │  - hallucination-and-citation │  - rest-api   │
    │               │  - multi-space-retrieval      │  - sse-proto  │
    │               │  - trace-and-cost-topology    │  - env-vars   │
    └───────────────┼───────────────────────────────┼───────────────┘
                    │            理论认知           │
                    │          (Theoretical)        │
                    └───────────────────────────────┘
```

---

## 1. 教程 Tutorials（从零入门与部署）

适合第一次接触本系统的开发者，跟随步骤完整走通：

- [快速上手指南 (本地单机运行)](tutorials/quickstart-local.md)：使用内置 Mock 模型与 PostgreSQL，5 分钟跑通三大应用。
- [腾讯云一键部署指南](tutorials/deploy-to-tencent-cloud.md)：通过 Docker Compose / docker run 与 Nginx 发布到腾讯云公网环境。

## 2. 操作指南 How-to Guides（面向特定任务的解决方案）

适合有明确操作目标的开发者：

- [导入与管理多知识空间](how-to/create-custom-space.md)：创建空间、导入文档/批量导入、混合检索验证、增量更新与租户隔离。
- [挂载代码仓库供 Coding Agent 自主修改](how-to/connect-git-repo.md)：挂载目录、提交任务、查看 Diff、沙箱模式与审批。
- [配置外部搜索引擎](how-to/configure-search-engine.md)：`local` / `duckduckgo` / `auto` 三种搜索后端与快照沉淀。
- [人工审查与代码合并](how-to/approve-code-changes.md)：在 Web 工作台审查 Diff、approve/reject 与 git 合并流程。

## 3. 技术参考 Reference（事实字典与契约定义）

供开发、接口联调和配置查询使用：

- [系统核心架构白皮书](../ARCHITECTURE.md)：顶层代码结构、模块流向与设计规范。
- [数据库全量 Schema 与 DDL](reference/database-schema.md)：PostgreSQL `l4` schema 16 张表（V1–V7 迁移、pgvector、无 JSONB）。
- [REST API 接口规范](reference/rest-api.md)：全量 HTTP 路由、请求/响应体与错误码。
- [SSE 流式事件协议规范](reference/sse-protocol.md)：10 类事件、订阅语义与典型事件序列。
- [环境变量字典](reference/env-variables.md)：端口、下层地址、运行模式、检索/计费/Trace 配置全项。

## 4. 原理探究 Explanation（设计哲学与取舍分析）

适合深入理解系统原理与算法选型：

- [为什么采用 Kernel-Profile 统一架构？](explanation/kernel-profile-architecture.md)：分析 Deep Research、Coding Agent 与 RAG 的技术同构性，以及内核能力边界与待补充清单（第四节）。
- [反幻觉证据溯源设计机制](explanation/hallucination-and-citation.md)：三层防线（不可篡改证据池 / Prompt 契约 / Verifier 二阶校验）与边界。
- [多知识空间路由与 Dense+BM25 混合重排](explanation/multi-space-retrieval.md)：空间语义路由打分、行对齐切片、哈希向量与 BM25 融合。
- [Trace 因果树与计费核算体系](explanation/trace-and-cost-topology.md)：X-Trace-Id 传播、L4 事件清单、用量三层汇总与前端看板。
- [前端设计架构](explanation/frontend-design-architecture.md)：信息架构、设计令牌与状态语义、按 AppType 隔离的单一任务运行时与 SSE 幂等归约、组件边界与验收清单。
- [测试设计与测试目录架构](explanation/testing-architecture.md)：测试分层、l4_test + pgvector 隔离、fake 替身与各 Profile 测试覆盖。

## 5. 项目过程与验收文档

- [项目验收报告](project_report.md)：BOUNDARY 验收标准逐项对照、测试统计、评测结果与关键证据。
- 阶段报告（每阶段的目标 / 做了什么 / 遇到的问题与解决）：
  - [P0 工程化与层间客户端](phase-reports/P0-工程化与层间客户端.md)
  - [P1.1 存储实体与双引擎连接](phase-reports/P1.1-存储实体与双引擎连接.md)
  - [P1.2 知识空间与混合检索](phase-reports/P1.2-知识空间与混合检索.md)
  - [P1.3 证据池与反幻觉校验](phase-reports/P1.3-证据池与反幻觉校验.md)
  - [P1.4 任务编排与 SSE 事件流](phase-reports/P1.4-任务编排与SSE事件流.md)
  - [P2.1 Multi-Space RAG Profile](phase-reports/P2.1-MultiSpaceRAG-Profile.md)
  - [P2.2 Deep Research Profile](phase-reports/P2.2-DeepResearch-Profile.md)
  - [P2.3 Coding Agent Profile](phase-reports/P2.3-CodingAgent-Profile.md)
  - [P2.4 三大应用场景化测试](phase-reports/P2.4-三大应用场景化测试.md)
  - [P3.1 REST API 路由层](phase-reports/P3.1-REST-API路由层.md)
  - [P3.2 Vue 3 统一工作台](phase-reports/P3.2-Vue3统一工作台.md)
  - [P4.1 容器化与部署配置](phase-reports/P4.1-容器化与部署配置.md)
  - [P4.2 端到端场景评测](phase-reports/P4.2-端到端场景评测.md)
  - [P4.3 部署与演示材料](phase-reports/P4.3-部署与演示材料.md)
- 评测与演示：
  - [端到端评测说明](eval/README.md)（Mock 15/15、真实 L1 15/15）
  - [演示视频与脚本](demo/README.md)（`l4-demo.mp4`，2 分 50 秒 + 6 张截图）
