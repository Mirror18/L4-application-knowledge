# L4 应用与知识层 · 测试设计文档

> 说明 L4 测试设计、目录架构、隔离方式与扩展规范。
> 入口：`cd L4-application-knowledge && .venv/bin/python -m pytest -q`（或根目录 `./scripts/test-all.sh`）。

## 1. 设计原则

1. **真实 PostgreSQL + pgvector，外部模型可控**：
   - 存储与向量检索使用真实 PostgreSQL `l4_test` schema + pgvector `vector` 列（维度随 `embedding_dim` 配置，V2 起不再固定 256）
     DDL 来自 `migrations/V1__init_schema.sql`；
   - 不使用 SQLite 内存库、不在 Python 侧计算向量相似度；
   - LLM 用测试内脚本化假实现（`ScriptedLLM` / `MockLLM` / `llm_mode="mock"`），不访问真实 L1；
   - L3 编排用 `FakeOrchestrator` 替换，避免依赖外部服务；Coding 沙箱用 `ContentSandbox` 替换；
   - Search 通过 `httpx.MockTransport` 或本地快照模拟。
2. **按内核分层 + Profile 场景化**：
   - Kernel 层：空间/切片/向量入库/混合检索、证据池/反幻觉、任务状态机/SSE、存储仓储；
   - Profile 层：RAG / Deep Research / Coding Agent 各自独立测试；
   - 接口层：REST 路由 + SSE + 内部回调；
   - 端到端：三大 Profile 走 Memory/Mock 的完整场景测试。
3. **隔离**：每用例前后 TRUNCATE 全部 16 张表（CASCADE）；session 结束 DROP `l4_test`；
   临时文件（仓库目录、报告、Trace）统一使用 `tmp_path`；测试进程开启 pgvector 扩展已在 DB 级安装。
4. **不引入兼容层测试**：只验证 PostgreSQL/schema/Flyway 迁移后的行为，不保留 SQLite 分支测试。

## 2. 测试分层与标记

| 层级 | 目标 | 文件 |
|---|---|---|
| 单元测试 | 配置校验（PG URL、256 维）、ID 前缀、切片/tokenize/哈希向量数学、证据收集/校验器、纯工具函数 | `unit/test_config.py`、`integration/test_store.py`（纯函数部分）、`integration/test_spaces.py`（纯函数部分）、`integration/test_evidence.py`、`integration/test_coding_profile.py`（diff 工具部分） |
| 集成测试 | `l4_test` 仓储 CRUD、pgvector 入库+SQL 检索、空间隔离/增量重建、TaskManager/EventStream、REST API、L1/L2/L3 客户端重试与 Trace | `integration/test_store.py`、`integration/test_spaces.py`、`integration/test_orchestrator.py`、`integration/test_api.py`、`unit/test_clients_phase0.py`、`integration/test_rag_profile.py`、`integration/test_research_profile.py`、`integration/test_coding_profile.py` |
| 端到端场景（e2e） | 三大应用 Profile 全链路：空间路由→检索→证据→引用→反幻觉、Research 快照/抓取、Coding Diff/沙箱/审批 | `e2e/test_e2e_profiles.py`（`pytestmark = pytest.mark.e2e`） |
| 健康检查 | 最小 app 装配 `/healthz` 与 Trace 头 | `unit/test_health.py` |

`pyproject.toml` 的 `[tool.pytest.ini_options]` 注册 `unit` / `integration` / `e2e` 标记并设 `asyncio_mode = "auto"`。

## 3. 测试目录架构

```text
L4-application-knowledge/
├── migrations/V1–V7*.sql              # 测试 schema l4_test（pgvector vector，V1–V7 迁移）
└── tests/
    ├── __init__.py
    ├── conftest.py                    # l4_test 建表/清理/session 删除；create_test_database()
    ├── fakes.py                       # FakeOrchestrator、ContentSandbox、ops_content_check
    ├── unit/                          # 无 DB：配置、健康检查、客户端/Trace 工具
    │   ├── test_config.py
    │   ├── test_health.py
    │   └── test_clients_phase0.py
    ├── integration/                   # PG+pgvector 仓储/检索、证据、编排、Profile、REST API
    │   ├── test_store.py
    │   ├── test_evidence.py
    │   ├── test_spaces.py
    │   ├── test_orchestrator.py
    │   ├── test_rag_profile.py
    │   ├── test_research_profile.py
    │   ├── test_coding_profile.py
    │   └── test_api.py
    └── e2e/                           # 三大 Profile 端到端场景与证据可追溯性
        └── test_e2e_profiles.py
```

> 目录按 `unit/`、`integration/`、`e2e/` 分层组织；公共夹具在 `tests/conftest.py`，替身在 `tests/stubs/` / `tests/fakes.py`，辅助脚本在 `tests/helpers/`。pytest 从 `tests/` 递归收集。

## 4. 覆盖重点

- **存储/pgvector**：16 张表 CRUD、外键级联、证据只读、平铺列/键值子表边界聚合、`vector` 入库与 `<=>` 检索、空间隔离；
- **检索质量**：Dense(pgvector)+BM25 融合排序、代码行号引用、增量内容哈希跳过、目录批量导入忽略隐藏/二进制；
- **反幻觉**：证据池稳定编号、引用角标校验、清单外引用净化、代码行号越界校验；
- **Profile**：RAG 路由与引用；Research 搜索/snapshot 空间/报告；Coding diff/沙箱/审批/重试/路径安全；
- **编排/API**：Task 状态流转、步骤时序、SSE 历史回放+实时订阅、同步/异步提交、取消与审批流；
- **客户端与 Trace**：幂等 GET 重试、LLM POST 不重试、4xx 不重试、L1 费用头解析、Trace 事件格式与别名归一化。

## 5. 扩展规范

- 向量/检索改动：必须在 `integration/test_spaces.py` 增加真实 SQL 检索断言，并检查 `embedding_dim` 维度与评分方向；
- 新业务表/列：通过 `migrations/V*.sql` 演进，同时更新 `conftest.py` 表清单与 `integration/test_store.py`；
- 新 Profile/新工具：先写纯逻辑单测（解析/校验/安全边界），再写假 LLM 的 Profile 端到端用例，最后补 `e2e/test_e2e_profiles.py`；
- 涉及外部服务一律注入 fake/`httpx.MockTransport`，不得在默认测试中访问真实 L1/L2/L3/网络。
