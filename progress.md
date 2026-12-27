# 项目推进进度日志 (Progress)

## 2026-12-27 (规划与架构基石落位)
- 完成三大应用（Deep Research / Coding Agent / 多知识空间 RAG）与统一内核的架构对齐；
- 确立 **Kernel-Profile 架构**，编写并产出 `ARCHITECTURE.md`；
- 编写完善的数据库架构设计，产出 DDL、ER 拓扑与说明文档 `docs/reference/database-schema.md`；
- 建立 Diátaxis 四象限文档架构，输出 `docs/README.md` 与原理解释 `docs/explanation/kernel-profile-architecture.md`；
- 更新项目边界说明 `BOUNDARY.md` 与开发规范 `CONVENTIONS.md`；
- 初始化工程跟踪机制：`task_plan.md`、`findings.md`、`progress.md`。

## 2026-12-27 (P0 工程化与下层客户端封装)
- 重构 `app_server/config.py`：`load_settings()` 每次读取环境变量，补齐模型/检索/计费/抓取配置项；
- 实现 `app_server/clients/`：`BaseHTTPClient` 指数退避重试与错误映射、`L1GatewayClient`（OpenAI 兼容 + 计费折算）、
  `L2AgentClient`、`L3WorkflowClient`、`MockLLMClient` 与 `create_clients()` 工厂；
- `app_server/trace.py`：可注入目录的 `Tracer`、`normalize_kind()` 契约归一化、`read_events()` 回读；
- 测试 `tests/test_clients_phase0.py` 8 项通过；阶段报告见 `docs/phase-reports/P0-工程化与层间客户端.md`。

## 2026-12-27 (P1.2 知识空间引擎与混合检索)
- `app_server/core/spaces/`：`text.py`（中英文分词/计数）、`chunking.py`（行对齐重叠切片）、
  `embeddings.py`（blake2b 哈希向量 + 余弦）、`engine.py`（空间 CRUD / 文档与代码入库 / Dense+BM25 融合检索 / 证据转换）；
- 增量入库：同 uri 内容哈希不变则 `skipped`，变化则重建切片与证据；
- 测试 `tests/test_spaces.py` 8 项通过；阶段报告 `docs/phase-reports/P1.2-知识空间与混合检索.md`。

## 2026-12-27 (P1.3 不可篡改证据池与反幻觉校验)
- `app_server/core/evidence/collector.py`：`EvidenceCollector` 序号稳定映射、重复 ID 不覆盖原文、`persist()` 落库、`render_context()` 提示词契约；
- `app_server/core/evidence/verifier.py`：`Verifier.verify_citations()` 校验 `[n]` 角标与 `path:line_start-line_end` 行号范围，`sanitize()` 输出安全文本；
- 测试 `tests/test_evidence.py` 8 项通过；阶段报告 `docs/phase-reports/P1.3-证据池与反幻觉校验.md`。

## 2026-12-27 (P1.4 任务生命周期管理与 SSE 事件流)
- `app_server/core/orchestrator/`：`state.py`（状态迁移矩阵 + TaskContext）、`event_stream.py`（任务级 SSE 总线，回放/实时/关闭）、
  `runtime.py`（Profile 门面：步骤三写、LLM 用量、证据发布、反幻觉校验、Trace）、`task_manager.py`（创建→驱动→终态→关闭流）；
- 测试 `tests/test_orchestrator.py` 6 项通过；阶段报告 `docs/phase-reports/P1.4-任务编排与SSE事件流.md`。

## 2026-12-27 (P2.1 Multi-Space RAG Profile)
- `app_server/apps/base.py`：JSON 解析、证据提示词拼装、引用明细生成、未验证标记追加；
- `app_server/apps/rag/`：`router.py`（空间语义路由打分）、`profile.py`（四步：路由→混检→带引用生成→反幻觉校验，无证据不调 LLM）；
- 测试 `tests/test_rag_profile.py` 5 项通过；阶段报告 `docs/phase-reports/P2.1-MultiSpaceRAG-Profile.md`。

## 2026-12-27 (P2.2 Deep Research Profile)
- `app_server/apps/research/`：`planner.py`（子问题拆解+兜底）、`crawler.py`（本地快照/DDG 搜索/网页正文提取）、
  `synthesizer.py`（长报告+反幻觉净化）、`profile.py`（规划→逐子问题抓取→交叉验证→报告，子步骤挂 parent_step_id）；
- 修复 HTML 提取 `<title>` 被 `<head>` 跳过深度吞掉、子步骤 `parent_step_id` 取值为 None 两个 bug；
- 测试 `tests/test_research_profile.py` 7 项通过；阶段报告 `docs/phase-reports/P2.2-DeepResearch-Profile.md`。

## 2026-12-27 (P2.3 Coding Agent Profile)
- `app_server/apps/coding/`：`diff_utils.py`（unified diff 生成/解析/应用 + 安全写文件）、
  `sandbox_runner.py`（本地子进程沙箱命令白名单 + L2 沙箱委托）、`patcher.py`（LLM 生成补丁）、
  `profile.py`（检索→补丁→沙箱反馈重试→落库→审批挂起）；
- `TaskManager` 新增 `_finalize_waiting_approval()` 与 `resolve_approval()`（approve→completed / reject→cancelled）；
- 测试 `tests/test_coding_profile.py` 14 项通过；阶段报告 `docs/phase-reports/P2.3-CodingAgent-Profile.md`。

## 2026-12-27 (P2.4 三大应用场景化端到端测试)
- 新增 `tests/test_e2e_profiles.py` 5 项：RAG 多空间隔离问答、Research 快照调研、Coding 修复+沙箱+审批、证据抽查三重重合、Profile 注册；
- Mock LLM 补齐：`[[SYNTHESIS]]` 报告结构对齐契约、`[[CODING_PATCH]]` 支持指令 `A` 改为 `B` 确定性替换；
- 阶段报告 `docs/phase-reports/P2.4-三大应用场景化测试.md`；全量 68 passed。

## 2026-12-27 (P3.1 REST API 路由层)
- `app_server/api/`：`deps.py`（AppState）、`errors.py`（统一错误体）、`routes_spaces.py`、`routes_tasks.py`（同步/异步/SSE/取消）、
  `routes_rag.py`、`routes_research.py`、`routes_coding.py`（补丁/预览/审批）、`app.py`（lifespan 装配 + Trace 中间件 + 系统端点）；
- 修复 `TaskManager.resolve_approval` 缺少 `InvalidTransitionError` 导入导致的 500；
- 测试 `tests/test_api.py` 7 项通过；阶段报告 `docs/phase-reports/P3.1-REST-API路由层.md`。

## 2026-12-27 (P3.2 Vue 3 统一工作台)
- `web/`：Vue 3 + Vite + TypeScript + TailwindCSS；`api.ts`（REST + SSE 订阅/轮询降级）、`store.ts`（全局状态）、
  组件 `EvidenceDrawer/CostMetrics/StepTimeline/DiffViewer/MarkdownView`，视图 `RagView/ResearchView/CodingView/SpacesView`；
- 修复：Coding `waiting_approval` 时 SSE 不关闭导致 loading 卡住与指标为 0；RAG 提示词补 `[[RAG_ANSWER]]` 标签让 Mock 走证据分支；
  `Verifier._claim_for` 按行取论断避免 URI 句点截断；
- Playwright 真实浏览器验证 4 个场景（首页/RAG+抽屉/Research/Coding+审批）无 console error；`npm run build` 通过；
- 阶段报告 `docs/phase-reports/P3.2-Vue3统一工作台.md`。

## 2026-12-27 (P4.1 容器化构建与部署配置)
- 新增 `Dockerfile`（Node 构建前端 → Python 运行时 + Nginx + supervisord，单容器双端口 8400/8080）、
  `docker-compose.yml`（卷/环境变量/host-gateway）、`deploy/nginx*.conf`（SSE 不缓冲 + /v1 反代）、`deploy/supervisord.conf`、`.dockerignore`；
- 新增教程 `docs/tutorials/quickstart-local.md` 与 `docs/tutorials/deploy-to-tencent-cloud.md`；
- 验证：`docker build` 成功；容器 healthy；8400/8080 与同源反代 200；容器内 `/traces/trace.jsonl` 落盘；
- 环境差异：本机 docker 无 compose 插件，用等价 `docker run` 验证并写入文档。

## 2026-12-27 (P4.2 端到端场景评测)
- 新增 `scripts/eval_e2e.py`（15 条用例：rag 5 / research 4 / coding 3 / anti_hallucination 3）+ `docs/eval/README.md`；
- Mock 模式 15/15（1.2s，2553 tokens，31 引用）；真实 L1（qwen3-0.6b）15/15（232s，11659 tokens，21 引用全部三重校验可追溯）；
- 修复：coding 用例空间路径与工作目录不一致、l1 模式未读环境变量 Key；
- 报告落盘 `docs/eval/{,l1/}eval-report.{json,md}`；阶段报告 `docs/phase-reports/P4.2-端到端场景评测.md`。

## 2026-12-27 (P4.3 部署脚本与演示材料)
- 新增 `scripts/deploy_tencent_cloud.sh`（CVM 一键部署，compose 优先回退 docker run）、`scripts/smoke.sh`（8 步端到端冒烟，实测全通过）；
- 录制 3 分钟演示视频 `docs/demo/l4-demo.mp4`（2 分 50 秒，1440×900 H.264，Playwright 真实浏览器 + 章节标题卡），
  6 张截图 `docs/demo/screenshots/`、录屏脚本 `docs/demo/record_demo.mjs`、章节说明 `docs/demo/README.md`；
- 未完成项：腾讯云公网部署（本机无云凭据/SSH 密钥，脚本已就绪待执行）；
- 阶段报告 `docs/phase-reports/P4.3-部署与演示材料.md`。

## 2026-12-27 (P5 文档收口与验收报告)
- 补齐 Diátaxis 四象限文档：Reference `rest-api.md` / `sse-protocol.md` / `env-variables.md`，
  Explanation `hallucination-and-citation.md` / `multi-space-retrieval.md` / `trace-and-cost-topology.md`，
  How-to `create-custom-space.md` / `connect-git-repo.md` / `configure-search-engine.md` / `approve-code-changes.md`；
- 重写 `docs/README.md` 四象限索引（含阶段报告/评测/演示入口）；
- 新增验收报告 `docs/project_report.md`（BOUNDARY 逐项核对、测试统计、评测结果、关键验证现场、未完成项）；
- 更新 `task_plan.md` 完成情况汇总；全量 75 passed。

## 2026-12-27 (前端设计架构与工作台重构)
- 新增 Explanation `docs/explanation/frontend-design-architecture.md`（信息架构、设计令牌与状态语义、按 AppType 隔离的单一任务运行时、SSE 10 类事件幂等归约表、组件边界、后端契约映射、MVP 边界与验收清单）；
- 同步 `ARCHITECTURE.md` §4/§5 与 `docs/README.md` 索引；
- 前端按设计重构：`tailwind.config.js` 语义色令牌、`style.css` 组件层；
  `store.ts` 引入 TaskController（按 AppType 分会话、SSE/轮询双模订阅、幂等 upsert、任务历史/取消、成本基线与累计口径）；
  新增 `AppHeader.vue` / `TaskResultCard.vue` / `TaskStatusBadge.vue` / `Toast.vue`；
  重写四个视图与 `EvidenceDrawer` / `StepTimeline` / `MarkdownView` / `DiffViewer` / `CostMetrics`，保留录屏脚本 DOM 锚点；
- 验证：`npm run build`（vue-tsc + vite）通过；Playwright 真实浏览器四场景 + 任务历史 + 混合检索 + Esc/方向键抽屉 + 会话隔离，console error 0；后端 `pytest` 75 passed。

- 联调修复：trace 中间件统一复用 `app_server.trace.new_trace_id`；全链路冒烟（L0–L4 + Trace）通过。

- 架构审计修复：Coding Agent 支持 workdir 内绝对路径归一化与本地文件读取、缺 files/space 提前 400 并禁止空跑 completed；`scripts/smoke.sh` 增加第 9 步 Coding 端到端冒烟；L4 客户端仅对幂等 GET 重试、LLM 成本优先取 L1 `X-Cost-Usd`；`L2Sandbox` 无工具调用不再误判 passed 且透传 trace_id；RAG `thread_id` 多轮落地消息持久化；任务取消走状态机。单测 79 passed。

- 架构重构（按重复功能下沉原则）：任务状态机/审批迁到 L3（`wf_l4_task` / `wf_l4_task_approval` + `/internal/orchestration/tasks/{execute,finalize}` 回调，新增 `L3TaskOrchestrator` 与 `l3_run_id`/`span_id` 字段）；删除 `LocalSandbox`，沙箱统一委托 L2 `test_runner` MCP；L4 全链路父 span 传播；单测 75 passed（`FakeOrchestrator`/`ContentSandbox` 测试替身），真实 L4→L3→L2→L1→L0 Coding+审批联调通过。
