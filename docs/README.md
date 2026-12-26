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
    │               │  - evidence-verifier          │  - rest-api   │
    │               │  - multi-retrieval            │  - sse-proto  │
    └───────────────┼───────────────────────────────┼───────────────┘
                    │            理论认知           │
                    │          (Theoretical)        │
                    └───────────────────────────────┘
```

---

## 1. 教程 Tutorials（从零入门与部署）

适合第一次接触本系统的开发者，跟随步骤完整走通：
- [快速上手指南 (本地单机运行)](tutorials/quickstart-local.md)：使用内置 SQLite 和轻量向量存储在 5 分钟内拉起 API 与前端。
- [腾讯云一键部署指南](tutorials/deploy-to-tencent-cloud.md)：通过 Docker Compose 和 Nginx 将服务发布到腾讯云公网环境。

## 2. 操作指南 How-to Guides（面向特定任务的解决方案）

适合有明确操作目标的开发者：
- [导入与管理多知识空间](how-to/create-custom-space.md)：如何上传本地 PDF/Markdown/TXT，并建立混合检索索引。
- [挂载代码仓库供 Coding Agent 自主修改](how-to/connect-git-repo.md)：如何配置本地/远程仓库并挂载 L2 隔离沙箱。
- [配置外部搜索引擎](how-to/configure-search-engine.md)：如何配置 DuckDuckGo、SearxNG 或商业搜索引擎后端。
- [人工审查与代码合并](how-to/approve-code-changes.md)：如何在 Web 工作台上比对 Unified Diff 并通过人工确认执行代码合并。

## 3. 技术参考 Reference（事实字典与契约定义）

供开发、接口联调和配置查询使用：
- [系统核心架构白皮书](../ARCHITECTURE.md)：顶层代码结构、模块流向与设计规范。
- [数据库全量 Schema 与 DDL](reference/database-schema.md)：包含所有表结构、字段含义、索引与 SQL 范例。
- [REST API 接口规范](reference/rest-api.md)：全量 HTTP 路由及 Pydantic 数据模型定义。
- [SSE 流式事件协议规范](reference/sse-protocol.md)：任务实时进度流与证据增量推送格式。
- [环境变量字典](reference/env-variables.md)：各端口、下层接入地址、Trace 目录等配置项。

## 4. 原理探究 Explanation（设计哲学与取舍分析）

适合深入理解系统原理与算法选型：
- [为什么采用 Kernel-Profile 统一架构？](explanation/kernel-profile-architecture.md)：分析 Deep Research、Coding Agent 与 RAG 的技术同构性。
- [反幻觉证据溯源设计机制](explanation/hallucination-and-citation.md)：如何从切片抽取到 Markdown 生成实现不可编造的证据链。
- [多知识空间路由与 Dense+BM25 混合重排](explanation/multi-space-retrieval.md)：混合检索算法与空间语义过滤。
- [Trace 因果树与计费核算体系](explanation/trace-and-cost-topology.md)：如何串联 L1/L2/L3 形成调用因果图并聚合成本。
