# SSE 流式事件协议（Reference）

> 端点：`GET /v1/tasks/{task_id}/events`
> Content-Type：`text/event-stream`
> 响应头：`Cache-Control: no-cache`、`Connection: keep-alive`、`X-Accel-Buffering: no`、`X-Trace-Id`
> 轮询回退：`GET /v1/tasks/{task_id}/events/history` 返回同一批事件的 JSON 数组

---

## 1. 事件格式

标准 SSE 帧：

```
event: <事件名>
data: {"task_id": "task_xxx", ...}

```

每条 `data` 都是 JSON 对象，且**一定包含 `task_id`**。

---

## 2. 事件类型

| `event` | 触发时机 | 关键字段 |
|---|---|---|
| `task` | 任务创建（pending）/ 开始执行（running）/ 挂起（waiting_approval） | `status`, `app_type`, `title`（创建时） |
| `step` | 每个步骤开始（`status=running`）与结束（`completed`/`failed`） | `step_id`, `step_index`, `step_name`, `step_type`, `status`, `output_payload`, `tokens_used`, `cost_usd`, `latency_ms` |
| `spaces` | RAG 完成空间路由 | `selected`: 空间 ID 数组 |
| `subquestions` | Research 完成子问题分解 | `sub_questions`: 字符串数组 |
| `files` | Coding 完成代码检索 | `files`: 文件路径数组 |
| `evidence` | 每加入一条证据 | `citation_index`, `evidence`: `EvidenceItem`（含 `uri` / `snippet` / `line_start` / `line_end` / `source_type`） |
| `metrics` | 每次 LLM 调用后 | `llm_calls`, `input_tokens`, `output_tokens`, `total_tokens`, `total_cost_usd`, `latency_ms` |
| `approval` | Coding 生成补丁后等待人工审批 | `patches[]`（`id` / `file_path` / `unified_diff` / `sandbox_status`）, `status: "waiting_approval"` |
| `approval_result` | 审批提交后 | `decision`, `review_status`, `status` |
| `done` | 任务终态（completed / failed / cancelled），事件流关闭 | `status`, `latency_ms`, `total_tokens`, `input_tokens`, `output_tokens`, `total_cost_usd`, `citation_count`（completed）；`error_message`（failed） |

---

## 3. 订阅语义

1. **历史回放**：`EventStream.subscribe(task_id, replay=True)` 先把已产生的事件按顺序回放，
   再持续推送实时事件；因此客户端即使在中途连接也能拿到完整进度。
2. **结束条件**：收到 `event: done` 后服务端发送关闭哨兵，HTTP 流结束；
   已完成的任务订阅会立刻回放全部历史并以 `done` 收尾（不会挂起）。
3. **审批挂起**：Coding 任务进入 `waiting_approval` 时**不发送 `done`、不关闭流**，
   直到 `POST /v1/apps/coding/{task_id}/review` 提交后发送 `approval_result` + `done` 并关闭。
4. **缓冲上限**：单任务事件历史最多保留 500 条（`deque(maxlen=500)`）。

---

## 4. 典型事件序列

### 4.1 RAG 任务（同步完成）

```
event: task        {"task_id":"task_x","status":"pending","app_type":"rag","title":"..."}
event: task        {"task_id":"task_x","status":"running"}
event: step        {"step_name":"空间路由","step_type":"routing","status":"running"}
event: step        {"step_name":"空间路由","status":"completed","output_payload":{"selected_spaces":[...]}}
event: spaces      {"selected":["sp_xxx"]}
event: step        {"step_name":"混合检索","step_type":"retrieval","status":"running"}
event: step        {"step_name":"混合检索","status":"completed","output_payload":{"hits":1,...}}
event: evidence    {"citation_index":1,"evidence":{"uri":"docs/refund.md","snippet":"...","line_start":1,"line_end":2}}
event: step        {"step_name":"生成回答","step_type":"synthesis","status":"running"}
event: metrics     {"llm_calls":1,"input_tokens":35,"output_tokens":12,"total_tokens":47,"total_cost_usd":0.0}
event: step        {"step_name":"生成回答","status":"completed","tokens_used":47}
event: step        {"step_name":"反幻觉校验","step_type":"verification","status":"running"}
event: step        {"step_name":"反幻觉校验","status":"completed","output_payload":{"verified":true,"unverified_indices":[]}}
event: done        {"status":"completed","latency_ms":43,"total_tokens":47,"citation_count":1}
```

### 4.2 Coding 任务（挂起等待审批）

```
event: task        {"status":"running"}
event: step        {"step_name":"代码检索","step_type":"retrieval",...}
event: files       {"files":["app/discount.py"]}
event: step        {"step_name":"生成补丁（第 1 轮）","step_type":"patch",...}
event: step        {"step_name":"沙箱测试（第 1 轮）","step_type":"sandbox","output_payload":{"status":"passed",...}}
event: evidence    {"citation_index":1,"evidence":{"source_type":"code_file","uri":"app/discount.py",...}}
event: approval    {"patches":[{"id":"patch_xxx","file_path":"app/discount.py","unified_diff":"...","sandbox_status":"passed"}],"status":"waiting_approval"}
event: task        {"status":"waiting_approval"}
   ... 等待人工审批（流保持打开） ...
event: approval_result {"decision":"approve","review_status":"approved","status":"completed"}
event: done        {"status":"completed","decision":"approve"}
```

---

## 5. 客户端实现要点

- **EventSource**：需要为每个事件名单独 `addEventListener`（`task/step/evidence/metrics/spaces/subquestions/files/approval/approval_result/done`）；
- **断线降级**：`EventSource.onerror` 时关闭连接，改为定时轮询 `/events/history` 并用游标去重
  （前端 `web/src/api.ts::subscribeTaskEvents` 即此实现）；
- **反向代理**：必须关闭响应缓冲（Nginx `proxy_buffering off;`）并延长 `proxy_read_timeout`，
  否则事件会被攒到任务结束才一次性下发。
