# L4 应用与知识层 · 开发与编码规范

> 本文是 L4 应用与知识层的代码与工程规范，供开发、重构、审查时遵守。

> **平台边界（2026-12-28）**：本规范仅约束本层原生契约与实现；外部统一入口、平台鉴权与入参/出参规范化由
> `api-gateway` 承担，内部地址与配置由 Nacos 下发。本层可整体替换为 GitHub 同类项目，替换约束见
> [`docs/layer-replacement-guide.md`](../docs/layer-replacement-guide.md)。

---

## 1. 语言与工具栈规范

- **Python 版本**：Python ≥ 3.11（充分利用强类型提示、`asyncio.TaskGroup` 与更高性能运行时）。
- **Web 框架**：FastAPI + Uvicorn。统一使用 Pydantic v2 定义入参/出参 Schema。
- **ORM 与数据访问**：SQLAlchemy 2.0 异步模式（`async with session_maker() as session:`）。禁止在业务层拼接裸 SQL。
- **包管理**：`pyproject.toml` 作为主要声明，`requirements.txt` 用于确定生产依赖。
- **前端技术栈**：Node.js ≥ 20，Vue 3 (Composition API / `<script setup lang="ts">`) + Vite + TailwindCSS / NaiveUI。

---

## 2. 目录职责与单向依赖

严格遵守以下单向依赖流向，禁止逆向引用或跨层循环导入：

```
Web 前端 (web/)
    │
    ▼ HTTP / SSE
API 路由 (app_server/api/)
    │
    ▼ 调用 Profile 接口
应用层 (app_server/apps/{research,coding,rag})
    │
    ▼ 依赖核心平台能力
核心内核 (app_server/core/{spaces,evidence,orchestrator,store,models})
    │
    ▼ 依赖外部客户端与通信
下层客户端与工具 (app_server/clients/, app_server/trace/)
```

- **`models/`** 只能被上层导入，不得依赖业务实现。
- **`apps/`** 相互之间严格解耦，不得相互导入；跨应用复用必须沉淀到 `core/`。
- **`clients/`** 仅负责调用下层（L1/L2/L3）以及 HTTP 重试、超时、错误映射。

---

## 3. 命名约定

- **数据库与实体 ID**：采用带业务语义前缀的统一编码（NanoID 或 UUID4 衍生），如：
  - 空间：`sp_doc_sales_01`
  - 资产：`art_guide_pdf`
  - 切片：`chk_001`
  - 证据：`ev_url_ddg_821`
  - 任务：`task_res_2026122601`
  - 步骤：`step_plan_01`
  - 补丁：`patch_fix_auth_01`
- **函数与变量**：Python 统一 `snake_case`；前端 TS 变量/方法统一 `camelCase`，组件名统一 `PascalCase`（如 `EvidenceDrawer.vue`）。
- **REST 端点**：统一复数名词与小写中划线，如 `/v1/tasks/{id}/events`、`/v1/spaces`。

---

## 4. 证据真实度与反幻觉强制规范

1. **不可篡改性**：`EvidenceItem.snippet` 必须是来自于爬虫原始 HTML、文档正文或 Git 仓库真实文件的未经修改切片，绝对不允许模型二次改写后当作“证据原文”存入。
2. **校验器（Verifier）规则**：在 Synthesizer 生成最终 Markdown 报告或回答时，必须调用 `verifier.verify_citations(text, evidence_pool)` 进行二阶验证：
   - 如果模型编造了不存在的证据 ID 或越界行号，校验器必须自动将其标注为 `unverified` 或降级剔除；
   - 严禁向用户呈现未经证据池背书的伪造链接。

---

## 5. Trace 与错误处理规范

1. **Trace 透传**：
   - API 请求入口如果收到请求头 `X-Trace-Id` 则沿用；若无则自动生成 `tr_<timestamp>_<hex>`；
   - 调用 L1、L2、L3 时必须通过 HTTP Header 透传该 `X-Trace-Id`；
   - 每一个关键步骤（检索、抓取、LLM 生成、沙箱测试）产生统一格式的 Trace JSONL 追加至 `$AICODING_TRACE_DIR`。
2. **异常处理原则**：
   - 外部网络异常（如 L1 超时或网络不可达）封装为 `GatewayUnavailableError` 并触发指数退避重试（最多 3 次）；
   - 严禁裸 `except Exception: pass`；所有被捕获的错误必须记录到对应任务的 `TaskStep` 中供前端展示。
3. **禁止静默兜底（降级必须显性）**：
   - 任何进入降级/兜底分支的地方（L1 能力缺失、超时、模型返回异常、使用配置默认值或本地估算替代远程能力）都**不得静默**，必须同时：
     a. 用 `logging.getLogger(__name__).warning(...)` 输出结构化日志，字段至少含 `event="degrade"`、`component`、`reason`、`fallback`、`trace_id`（有任务时带 `task_id`）；
     b. 写一条 Trace 事件：`tracer.trace(..., kind="tool", name="degrade.<component>", status="degraded", attrs={reason, fallback})`；
     c. 在返回结构/步骤 `output_payload`/任务 `extras` 里带 `degraded: [{component, reason, fallback}]`，前端可见。
   - 同一降级原因在同一进程**首次触发打 INFO 一次性日志**，后续降 DEBUG，避免刷屏；
   - 不允许用 `try/except: pass` 或默认值悄悄吃掉能力缺失；不可兜底的场景（如生产环境的 embedding）应直接报错，需显式配置（如 `AICODING_ALLOW_HASH_FALLBACK=true`）才允许回退。

---

## 6. 测试与质量门禁

- **单元测试**：使用 `pytest` + `pytest-asyncio`。对核心 `spaces` 检索、`evidence` 校验、`diff` 补丁解析实现 100% 单元测试。
- **集成测试**：提供 Mock 模式的 L1/L2/L3 服务桩，无需依赖外部实体即可在 CI 中跑通三大应用端到端冒烟测试。
