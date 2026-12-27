# AICoding L4 · 应用与知识层 (Application & Knowledge Layer)

> 基于 Kernel-Profile 统一架构，以知识空间、证据溯源与任务编排为底座，同时提供 **Deep Research Agent**、**Coding Agent** 与 **多知识空间 RAG 助手**。

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python: 3.11+](https://img.shields.io/badge/Python-3.11+-green.svg)](pyproject.toml)
[![Vue: 3.4+](https://img.shields.io/badge/Vue-3.4+-brightgreen.svg)](web/)
[![API: :8400](https://img.shields.io/badge/API-Port_8400-orange.svg)](app_server/)
[![Web: :8080](https://img.shields.io/badge/Web-Port_8080-purple.svg)](web/)

---

## 一、系统定位与三大应用

在 AICoding 分层架构中，L4 是串联 L0–L3 能力并面向终端用户的交付层。我们通过通用内核抽象，在一个系统中无缝集成三大高频应用形态：

| 应用形态 | 核心逻辑与价值 | 证据形式 |
|---|---|---|
| **🔬 Deep Research Agent** | 输入复杂课题 → 规划子问题树 → 并行网络检索抓取 → 证据交叉比对 → 输出带可信引用的长篇分析报告 | 原始网页快照、权威引用 URL、检索抓取时间戳 |
| **💻 Coding Agent** | 输入仓库与需求 → 符号与 AST 依赖分析 → 生成修改方案与 Unified Diff → L2 沙箱运行测试并自我修正 → 人工审查合并 | 仓库代码行号定位（`path:line_start-line_end`）、沙箱测试输出 |
| **📚 多知识空间 RAG 助手** | 平台公共文档与企业多租户空间隔离 → 语义路由 → Dense + BM25 混合重排 → 结构化问答 | 文档片段、章节切片 ID、置信度分数 |

---

## 二、系统架构概览

```
  ┌────────────────────────────────────────────────────────┐
  │         统一工作台 Web UI (Vue 3 / Vite :8080)          │
  │  [Deep Research]    [Coding Assistant]    [Multi-RAG]  │
  │  - 统一证据抽屉 (Citation Drawer) - 实时成本看板 (:8100) │
  └───────────────────────────┬────────────────────────────┘
                              │ HTTP / SSE (:8400)
                              ▼
┌──────────────────────────────────────────────────────────┐
│ L4 API 接入层 (FastAPI :8400)                             │
├──────────────────────────────────────────────────────────┤
│ 三大应用特化层 (App Profiles)                             │
│   ├── Deep Research Profile   (子问题拆解/抓取/报告合成) │
│   ├── Coding Agent Profile    (代码检索/Diff修补/沙箱反馈)│
│   └── Multi-Space RAG Profile (空间路由/混合检索/引用生成)│
├──────────────────────────────────────────────────────────┤
│ 平台通用内核 (Core Kernel)                                │
│   ├── spaces/        (多模态知识空间: 文档/代码/快照)    │
│   ├── evidence/      (证据收集池、反幻觉 Verifier)       │
│   ├── orchestrator/  (任务生命周期状态机、SSE 事件广播)   │
│   └── store/         (SQLAlchemy 2.0 Async: PostgreSQL/asyncpg) │
├──────────────────────────────────────────────────────────┤
│ 契约客户端 (Clients)                                     │
│   ├── L1 Gateway Client (:8100)  - 统一大模型路由与计费  │
│   ├── L2 Agent Client   (:8200)  - 工具调用与测试沙箱    │
│   ├── L3 Workflow Client(:8300)  - 长生命周期任务编排    │
│   └── Trace Client               - X-Trace-Id 全链路追踪 │
└──────────────────────────────────────────────────────────┘
```

---

## 三、快速上手 (Quick Start)

### 1. 本地单机启动（默认自带 Mock 模型 + 共享 PostgreSQL，需先启动基础设施）

```bash
# 1. 克隆代码并进入目录
cd L4-application-knowledge

# 2. 安装 Python 后端依赖
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. 启动后端 API 服务 (:8400)
python -m app_server

# 4. 另起终端启动统一全栈前端控制台 (:8080)
cd ../admin
npm install
npm run dev
```

浏览器打开 `http://localhost:8080` 即可开始使用。

### 2. Docker Compose 一键启动（生产部署）

```bash
# 配置环境变量 (指向下层 L1/L2/L3 地址或采用默认值)
cp .env.example .env

# 一键构建与拉起
docker compose up -d --build

# 检查健康检查状态
curl http://localhost:8400/healthz
```

---

## 四、核心端点契约 (REST API)

| 方法 | 端点 | 描述 |
|---|---|---|
| `GET` | `/healthz` | 服务健康检查 |
| `POST` | `/v1/spaces` | 创建知识空间（指定类型为 doc / code / web） |
| `GET` | `/v1/spaces` | 列出所有空间与索引切片状态 |
| `POST` | `/v1/tasks` | 提交通用任务（支持 research / coding / rag） |
| `GET` | `/v1/tasks/{id}` | 查询任务详情、Token 消耗与计费数据 |
| `GET` | `/v1/tasks/{id}/events` | SSE 流式长连接，实时接收步骤日志与证据增量 |
| `POST` | `/v1/apps/coding/{id}/review`| 审批 Coding Agent 生成的 Diff 补丁（approve/reject） |
| `POST` | `/v1/apps/rag/query` | 针对指定空间列表发起跨空间问答 |

---

## 五、项目文档导航

遵循 **Diátaxis 四象限体系**，完整技术文档归档于 `docs/`：

- **入门与部署**：
  - [5分钟快速启动教程](docs/tutorials/quickstart-local.md)
  - [腾讯云生产部署指南](docs/tutorials/deploy-to-tencent-cloud.md)
- **操作指南 (How-to)**：
  - [导入企业私有知识库指南](docs/how-to/create-custom-space.md)
  - [挂载代码库与配置测试沙箱](docs/how-to/connect-git-repo.md)
  - [配置外部搜索引擎](docs/how-to/configure-search-engine.md)
  - [代码变更审查与合并操作](docs/how-to/approve-code-changes.md)
- **技术参考 (Reference)**：
  - [系统架构白皮书](ARCHITECTURE.md)
  - [数据库完整表结构与 DDL](docs/reference/database-schema.md)
  - [REST API 接口规范](docs/reference/rest-api.md)
  - [SSE 流式事件协议](docs/reference/sse-protocol.md)
  - [环境变量字典](docs/reference/env-variables.md)
- **设计原理 (Explanation)**：
  - [Kernel-Profile 架构原理剖析](docs/explanation/kernel-profile-architecture.md)
  - [反幻觉证据溯源设计](docs/explanation/hallucination-and-citation.md)
  - [多空间混合检索与重排](docs/explanation/multi-space-retrieval.md)
  - [全链路 Trace 与计费追踪机制](docs/explanation/trace-and-cost-topology.md)
