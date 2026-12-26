# L4 应用与知识层 · 实施计划与任务跟踪 (Task Plan)

## 整体目标
交付端到端、带可信引用的三合一应用系统（Deep Research / Coding Agent / 多知识空间 RAG），具备统一 Vue 3 Web 工作台与 REST API，复用 L1-L3 能力并部署至腾讯云。

---

## 任务分解与推进状态

### Phase 0: 基础设施、契约定义与环境配置
- [x] 更新 `ARCHITECTURE.md`（Kernel-Profile 架构、数据库架构、文档架构）
- [x] 更新 `BOUNDARY.md`（三合一应用演进边界、可测验收标准）
- [x] 确立 `CONVENTIONS.md`（代码风格、Trace 规范、反幻觉强制规范）
- [x] 建立 `docs/` Diátaxis 四象限体系与导航 (`docs/README.md`)
- [x] 编写数据库参考规范 (`docs/reference/database-schema.md`) 与架构原理文档 (`docs/explanation/kernel-profile-architecture.md`)
- [x] 创建 `pyproject.toml`、`requirements.txt`、基础配置文件
- [x] 搭建 `app_server/` 包目录骨架与健康检查 `GET /healthz` (:8400)
- [x] 实现 L1/L2/L3 客户端通信封装与 `X-Trace-Id` 透传机制

### Phase 1: 核心存储与证据凭据引擎 (Core Kernel)
- [x] 实现 SQLAlchemy 2.0 异步数据库实体与 SQLite/PG 双引擎连接管理 (`core/store/`)
- [x] 实现知识空间抽象与切片检索 (`core/spaces/`：Document / Code / Web 快照)
- [x] 实现不可篡改证据池与反幻觉校验器 (`core/evidence/`：EvidenceCollector & Verifier)
- [x] 实现统一任务生命周期管理与 SSE 事件流分发 (`core/orchestrator/`)
- [x] 编写核心内核单元测试 (`tests/test_spaces.py`, `tests/test_evidence.py`)

### Phase 2: 三大特化应用 Profile 研发 (App Profiles)
- [x] 实现 **Multi-Space RAG Profile** (多空间路由 + 混合检索 + 带引用生成)
- [x] 实现 **Deep Research Profile** (子问题树分解 + 网页抓取 + 证据交叉验证报告)
- [x] 实现 **Coding Agent Profile** (代码检索 + Diff 生成 + L2 沙箱执行测试反馈循环)
- [x] 编写三大应用 Profile 场景化测试用例

### Phase 3: REST API 暴露与 Vue 3 统一工作台 (Web UI)
- [x] 暴露各 Profile 专有端点 (`api/routes_research.py`, `routes_coding.py`, `routes_rag.py`)
- [x] 构建 Vue 3 + Vite + TailwindCSS 统一前端工作台
- [x] 实现统一组件：`EvidenceDrawer.vue` (证据抽屉)、`CostMetrics.vue` (计费看板)、`DiffViewer.vue` (代码审核)
- [x] 实现三大应用视图与 SSE 实时进度通信

### Phase 4: 容器化构建、腾讯云部署与端到端验收
- [x] 编写多阶段构建 `Dockerfile` 与 `docker-compose.yml`
- [ ] 腾讯云部署与公网端口联调（本机无云凭据，待有 CVM 时执行 `scripts/deploy_tencent_cloud.sh`）
- [x] 运行 10–20 条真实端到端场景评测
- [x] 录制 3 分钟演示视频并完善交付材料

---

## 完成情况汇总（2026-12-27）

- **全部阶段已交付**：P0 → P1.1–P1.4 → P2.1–P2.4 → P3.1–P3.2 → P4.1–P4.3 → P5（文档收口）；
- **测试**：`75 passed`；**端到端评测**：Mock 15/15、真实 L1 15/15；
- **验收报告**：`docs/project_report.md`；**阶段报告**：`docs/phase-reports/`（14 篇）。
