# Trace 因果树与计费核算体系（Explanation）

> 对应实现：`app_server/trace.py`（Trace JSONL）、`app_server/clients/`（下游调用与用量）、
> `app_server/core/orchestrator/runtime.py`（用量汇总与 `metrics` 事件）、
> `web/src/components/CostMetrics.vue`（前端成本看板）。

---

## 1. 契约：与父仓库一致的 Trace 格式

父仓库 `docs/integration.md` 规定每层把事件以 JSONL 追加到 `$AICODING_TRACE_DIR`，
请求头 `X-Trace-Id` 贯穿整条调用链。L4 的每条事件固定 15 个字段：

```json
{
  "ts": "2026-12-27T02:00:00.123456+00:00",
  "trace_id": "tr_20261227020000_ab12cd34",
  "span_id": "sp_5f3a...",
  "parent_id": null,
  "layer": "L4",
  "kind": "llm",
  "name": "synthesize_report",
  "model": "qwen3-0.6b",
  "input_tokens": 812,
  "output_tokens": 305,
  "cost_usd": 0.0,
  "latency_ms": 12450,
  "status": "ok",
  "error": null,
  "attrs": {"task_id": "task_xxx", "step_id": "step_xxx"}
}
```

- `kind` 取值受父仓库白名单约束：`llm / tool / agent_run / workflow_step / workflow_run / approval / eval / app_task`；
  L4 内部细分事件类型经 `normalize_kind()` 归一化（检索 / 抓取 / 校验 / 沙箱 → `tool`），
  细分类型保留在 `attrs.step_type`；
- 同一任务的 L4 事件共享 `trace_id`，`attrs.task_id` 关联任务，`attrs.step_id` 关联步骤；
- 文件写入用线程锁串行追加（`Tracer.record_event`），保证单进程多协程并发不串行写坏。

---

## 2. `X-Trace-Id` 传播链路

```
浏览器/客户端
   │  X-Trace-Id: tr_xxx（可缺省）
   ▼
FastAPI 中间件 trace_middleware
   ├─ 有则沿用，无则生成 tr_<12hex>
   ├─ request.state.trace_id = trace_id
   └─ 响应头回写 X-Trace-Id
   ▼
路由（routes_*）
   ├─ 任务创建：trace_id 传入 TaskCreate → tasks.trace_id 落库
   └─ 返回体/响应头带 trace_id
   ▼
TaskManager / Runtime
   ├─ Runtime.trace(...) 写 L4 事件到 trace.jsonl
   ├─ L1GatewayClient.chat(trace_id=...)  → Header X-Trace-Id → L1 网关
   ├─ L2AgentClient.run_task(trace_id=...) → Header X-Trace-Id → L2
   └─ L3WorkflowClient.*(trace_id=...)    → Header X-Trace-Id → L3
```

- 下游客户端的 `BaseHTTPClient.request()` 统一在 header 里注入 `X-Trace-Id`；
- 因此同一 `trace_id` 会在 L1/L2/L3 各自的 trace 文件里出现，L5 可按 `trace_id` 把
  L4 → L3 → L2 → L1 → L0 的事件串成一棵调用树。

---

## 3. L4 事件清单

| 事件 `name` | `kind` | 触发点 | 关键 `attrs` |
|---|---|---|---|
| `task_created` | `app_task` | `TaskManager.create_task` | `task_id`, `app_type` |
| `task_started` | `app_task` | `run_task` 进入 | `task_id`, `app_type` |
| 步骤名（如「混合检索」） | `tool` | `Runtime.step()` 退出（成功/失败） | `task_id`, `step_id`, `step_type` |
| `plan_subquestions` / `generate_patch` / `synthesize_report` | `llm` | `Runtime.llm_chat()` | `task_id`, `model`, tokens, `cost_usd`, `latency_ms` |
| `coding_patch_review_requested` | `approval` | Coding 生成补丁后挂起 | `task_id`, `patches[]`, `sandbox_status` |
| `coding_patch_reviewed` | `approval` | 人工审批提交 | `task_id`, `decision`, `review_status`, `comment` |
| `task_waiting_approval` | `approval` | `TaskManager` 挂起收尾 | `task_id`, `app_type` |
| `task_completed` / `task_failed` | `app_task` | 任务终态 | `task_id`, `citations`（完成）/ `error`（失败） |

---

## 4. 用量与成本核算

### 4.1 数据来源

| 指标 | 来源 |
|---|---|
| `input_tokens` / `output_tokens` | L1 `/chat/completions` 响应体的 `usage.prompt_tokens / completion_tokens`（Mock 模式由 MockLLM 估算） |
| `latency_ms`（LLM 单次） | `L1GatewayClient.chat()` 内 `time.perf_counter()` 差值 |
| `cost_usd`（单次） | `(prompt_tokens × 输入单价 + completion_tokens × 输出单价) / 1_000_000` |
| `latency_ms`（任务） | `TaskManager.run_task()` 起止差值 |
| 步骤耗时 | `Runtime.step()` 起止差值 |

- 单价来自环境变量 `AICODING_PRICE_INPUT_PER_1M_USD` / `AICODING_PRICE_OUTPUT_PER_1M_USD`（默认 0）；
  真实计费以 L1 网关 `/admin/usage`、`/admin/costs` 为准，L4 侧做本地折算展示；
- 折算人民币用 `AICODING_USD_TO_RMB_RATE`（默认 7.2），前端 `CostMetrics.vue` 同时展示 `$` 与 `¥`。

### 4.2 三层汇总

```
单次 LLM 调用（Runtime.llm_chat）
   ├─ StepHandle.add_usage(tokens, cost)       → task_steps.tokens_used / cost_usd
   ├─ TaskContext.record_usage(...)            → tasks.input_tokens / output_tokens / total_cost_usd
   ├─ SSE `metrics` 事件                        → 前端 CostMetrics 实时刷新
   └─ Trace `llm` 事件（input_tokens/output_tokens/cost_usd/latency_ms）
```

- `TaskRead.total_tokens = input_tokens + output_tokens`（`TaskContext.total_tokens` 计算属性）；
- 步骤级 `tokens_used` 只统计该步骤内发生的 LLM 调用（如 `生成回答` 步骤），
  没有 LLM 的步骤（检索 / 校验 / 沙箱）为 0；
- 任务失败时也会把已产生的用量写入 `tasks`（`_finalize_failure`），保证成本可见。

### 4.3 前端实时看板

`web/src/components/CostMetrics.vue` 展示：`LLM 调用次数 / Prompt Tokens / Completion Tokens / 总 Tokens /
成本（USD + ¥）/ 最近耗时`。数据来源：

1. 任务执行中：SSE `metrics` 事件（`Runtime.llm_chat` 每次调用后广播）；
2. 任务结束：`GET /v1/tasks/{id}` 的 `input_tokens / output_tokens / total_tokens / total_cost_usd / latency_ms`。

---

## 5. 观测与排查建议

| 想查什么 | 命令 |
|---|---|
| 某任务的全链路事件 | `grep '"trace_id": "tr_xxx"' traces/trace.jsonl` |
| 某任务在 L1 的用量明细 | `curl "http://127.0.0.1:8100/admin/usage?trace_id=..."`（L1 管理 API） |
| L4 所有 LLM 事件 | `grep '"layer": "L4".*"kind": "llm"' traces/trace.jsonl` |
| 失败事件 | `grep '"status": "error"' traces/trace.jsonl` |
| 任务 Token/成本 | `GET /v1/tasks/{id}` 或 PostgreSQL `SELECT total_tokens, total_cost_usd FROM l4.tasks WHERE id=...` |

**成本口径**：L4 优先读取 L1 非流式响应头 `X-Cost-Usd`（与 L1 `/admin/usage` 同源，避免两处维护单价表）；
仅在网关未回传该头（如 Mock LLM 或旧版兼容网关）时回退本地单价折算。
