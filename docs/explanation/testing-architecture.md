# L4 应用与知识层 · 测试设计文档

> 说明 L4 测试设计、目录架构、隔离方式与扩展规范。
> 入口：`cd L4-application-knowledge && .venv/bin/python -m pytest -q`（或根目录 `./scripts/test-all.sh`）。

## 1. 设计原则

1. **真实 PostgreSQL + pgvector，外部模型可控**：
   - 存储与向量检索使用真实 PostgreSQL `l4_test` schema + `public.vector(256)` + HNSW 索引，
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
3. **隔离**：每用例前后 TRUNCATE 全部 10 张表（CASCADE）；session 结束 DROP `l4_test`；
   临时文件（仓库目录、报告、Trace）统一使用 `tmp_path`；测试进程开启 pgvector 扩展已在 DB 级安装。
4. **不引入兼容层测试**：只验证 PostgreSQL/schema/Flyway 迁移后的行为，不保留 SQLite 分支测试。

## 2. 测试分层与标记

| 层级 | 目标 | 文件 |
|---|---|---|
| 单元测试 | 配置校验（PG URL、256 维）、ID 前缀、切片/tokenize/哈希向量数学、证据收集/校验器、纯工具函数 | `test_config.py`、`test_store.py`（纯函数部分）、`test_spaces.py`（纯函数部分）、`test_evidence.py`、`test_coding_profile.py`（diff 工具部分） |
| 集成测试 | `l4_test` 仓储 CRUD、pgvector 入库+SQL 检索、空间隔离/增量重建、TaskManager/EventStream、REST API、L1/L2/L3 客户端重试与 Trace | `test_store.py`、`test_spaces.py`、`test_orchestrator.py`、`test_api.py`、`test_clients_phase0.py`、`test_rag_profile.py`、`test_research_profile.py`、`test_coding_profile.py` |
| 端到端场景（e2e） | 三大应用 Profile 全链路：空间路由→检索→证据→引用→反幻觉、Research 快照/抓取、Coding Diff/沙箱/审批 | `test_e2e_profiles.py`（`pytestmark = pytest.mark.e2e`） |
| 健康检查 | 最小 app 装配 `/healthz` 与 Trace 头 | `test_health.py` |

`pyproject.toml` 的 `[tool.pytest.ini_options]` 注册 `unit` / `integration` / `e2e` 标记并设 `asyncio_mode = "auto"`。

## 3. 测试目录架构

```text
L4-application-knowledge/
├── migrations/V1__init_schema.sql     # 测试 schema l4_test 的 DDL 来源（含 pgvector vector(256) + HNSW）
└── tests/
    ├── conftest.py                    # 测试库常量、l4_test 重建/清理/session 删除、create_test_database() 工厂
    ├── fakes.py                       # FakeOrchestrator、ContentSandbox、ops_content_check 等外部依赖替身
    ├── test_config.py                 # .env 兜底、PG URL 校验、embedding_dim=256、层专属环境变量覆盖
    ├── test_health.py                 # /healthz 与 X-Trace-Id 响应头
    ├── test_clients_phase0.py         # 配置读取、L1/L2/L3 客户端重试/不重试/费用头/Trace 契约、mock 模式
    ├── test_store.py                  # PG 初始化/扩展/连接、空间/资产/切片/证据/任务/步骤/引用/补丁/会话 CRUD
    ├── test_spaces.py                 # 切片边界、tokenize、哈希向量、pgvector 混合检索、代码/目录入库、空间隔离
    ├── test_evidence.py               # 证据固定编号/不可覆盖、上下文渲染、引用校验/代码行号/净化、持久化幂等
    ├── test_orchestrator.py           # TaskManager 步骤/引用/指标/失败终态、EventStream 回放与订阅、过滤/Profile 注册
    ├── test_rag_profile.py            # 空间路由、RAG 端到端、伪造引用、无证据降级、自动路由
    ├── test_research_profile.py       # HTML 提取/结果解析、本地/DDG 搜索、网页快照沉淀、伪造引用净化、无证据降级
    ├── test_coding_profile.py         # unified diff 生成/解析/应用/路径逃逸防护、补丁重试、沙箱、审批、workdir 边界
    ├── test_api.py                    # REST/SSE：系统接口、空间上传/挂载/检索/删除、RAG/Research/Coding、任务同步/异步/取消
    └── test_e2e_profiles.py           # 三大 Profile 端到端场景、证据可追溯性、Profile 注册
```

### 关键夹具与隔离

- `tests/conftest.py`
  - `TEST_DATABASE_URL`（默认 `postgresql+asyncpg://aicoding:aicoding@127.0.0.1:55432/aicoding`）、`TEST_SCHEMA=l4_test`；
  - session autouse：读取 `migrations/V1__init_schema.sql` 替换 schema 前缀执行建表，结束 `DROP SCHEMA l4_test CASCADE`；
  - 用例 autouse：`TRUNCATE` 10 张表 `RESTART IDENTITY CASCADE`；
  - `create_test_database()`：返回绑定 `l4_test` schema 的 `Database`；测试显式 `await db.init()` 验证迁移到位并 `close()`；
  - 测试进程设置 `AICODING_L4_DATABASE_URL` / `AICODING_L4_DB_SCHEMA` 指向测试库，清除 MQ 环境变量，避免误连真实 RabbitMQ。
- `tests/fakes.py`
  - `FakeOrchestrator`：模拟 L3 编排回调（execute/finalize）；
  - `ContentSandbox`：模拟 Coding 测试执行结果，可返回通过/失败用于补丁重试路径。
- 测试内的脚本化 LLM：`RagProfile`/`ResearchProfile`/`CodingProfile` 测试各自定义 `ScriptedLLM`/`PatchLLM`，
  按 prompt 标记返回结构化内容，并记录调用次数以断言调用顺序与重试。
- API 测试：`TestClient` + 自定义 `Settings`（`chunk_size`、`embedding_dim=256`、`retrieval_top_k` 等）+ 临时
  `data_dir`/`trace_dir`；异步生命周期内真实创建 `Database`/`SpaceEngine`/`TaskManager`。

## 4. 覆盖重点

- **存储/pgvector**：10 张表 CRUD、外键级联、证据只读、JSONB 往返、`vector(256)` 入库与 `<=>` 检索、HNSW、空间隔离；
- **检索质量**：Dense(pgvector)+BM25 融合排序、代码行号引用、增量内容哈希跳过、目录批量导入忽略隐藏/二进制；
- **反幻觉**：证据池稳定编号、引用角标校验、清单外引用净化、代码行号越界校验；
- **Profile**：RAG 路由与引用；Research 搜索/snapshot 空间/报告；Coding diff/沙箱/审批/重试/路径安全；
- **编排/API**：Task 状态流转、步骤时序、SSE 历史回放+实时订阅、同步/异步提交、取消与审批流；
- **客户端与 Trace**：幂等 GET 重试、LLM POST 不重试、4xx 不重试、L1 费用头解析、Trace 事件格式与别名归一化。

## 5. 扩展规范

- 向量/检索改动：必须在 `test_spaces.py` 增加真实 SQL 检索断言，并检查 `vector(256)` 维度与评分方向；
- 新业务表/列：通过 `migrations/V*.sql` 演进，同时更新 `conftest.py` 表清单与 `test_store.py`；
- 新 Profile/新工具：先写纯逻辑单测（解析/校验/安全边界），再写假 LLM 的 Profile 端到端用例，最后补 `test_e2e_profiles.py`；
- 涉及外部服务一律注入 fake/`httpx.MockTransport`，不得在默认测试中访问真实 L1/L2/L3/网络。
