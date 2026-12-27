# REST API 接口规范（Reference）

> 适用版本：L4 Application & Knowledge Layer v0.1.0
> 基础地址：`http://<host>:8400`（容器部署时也可经 Web 端口 `:8080` 同源访问）
> 所有接口统一返回 `X-Trace-Id` 响应头；请求头可带 `X-Trace-Id` 用于全链路追踪。

---

## 1. 通用约定

### 1.1 错误响应体

```json
{
  "error": {
    "code": "task_not_found",
    "message": "任务不存在: task_xxx",
    "type": "not_found"
  }
}
```

| HTTP 状态 | 典型 `code` | 场景 |
|---|---|---|
| 400 | `bad_request` / `invalid_app_type` / `directory_not_found` | 参数缺失、类型非法 |
| 404 | `space_not_found` / `task_not_found` / `thread_not_found` / `patch_file_not_found` | 资源不存在 |
| 409 | `invalid_state` | 任务状态不允许该操作（如重复审批） |
| 500 | `internal_error` | 未捕获异常兜底 |

### 1.2 任务状态机

```
pending ──▶ running ──┬──▶ completed
                      ├──▶ failed ──▶ running（人工重试）
                      ├──▶ waiting_approval ──┬──▶ completed (approve)
                      │                       └──▶ cancelled (reject)
                      └──▶ cancelled
```

---

## 2. 系统端点

### `GET /healthz`
健康检查。返回 `200 {"status":"ok"}`。

### `GET /v1/system/info`
运行时配置摘要（不返回密钥）。

```json
{
  "version": "0.1.0",
  "llm_mode": "mock",
  "sandbox_mode": "l2",
  "search_provider": "local",
  "default_model": "qwen3-0.6b",
  "gateway_url": "http://127.0.0.1:8100/v1",
  "agent_url": "http://127.0.0.1:8200",
  "workflow_url": "http://127.0.0.1:8300",
  "retrieval_top_k": 6,
  "usd_to_rmb_rate": 7.2,
  "trace_dir": "traces"
}
```

### `GET /v1/system/downstream`
规范化探测 L1/L2/L3 可达性（保留 `l1`/`l2`/`l3` 顶层键，同时提供统一 `services` 结构）：

```json
{
  "checked_at": "2026-12-27T10:00:00Z",
  "overall": "degraded",
  "services": {
    "l1": {"service": "l1", "url": "http://127.0.0.1:8100/v1", "status": "ok", "ok": true,
           "latency_ms": 3.2, "models": ["qwen3-0.6b"]},
    "l2": {"service": "l2", "url": "http://127.0.0.1:8200", "status": "ok", "ok": true,
           "latency_ms": 1.1, "detail": {"status": "ok"}},
    "l3": {"service": "l3", "url": "http://127.0.0.1:8300", "status": "unavailable",
           "ok": false, "latency_ms": 120.0, "error": "..."}
  },
  "l1": {"...": "同 services.l1"},
  "l2": {"...": "同 services.l2"},
  "l3": {"...": "同 services.l3"}
}
```
`status` ∈ `ok | unavailable | mock_or_disabled`；`overall` ∈ `ok | degraded`。

---

## 3. 知识空间 `/v1/spaces`

### `POST /v1/spaces`
创建知识空间。

请求体：

```json
{
  "name": "客服知识库",
  "space_type": "document",          // document | code_repo | web_snapshot
  "description": "退款、售后等客服文档", // 用于语义路由
  "tenant_id": "default",
  "is_public": true,
  "config": {"chunk_size": 800, "chunk_overlap": 100}
}
```

响应：`SpaceRead`（`id` 形如 `sp_xxx`、`created_at`、`updated_at` 等）。

### `GET /v1/spaces?tenant_id=`
列出空间，每项附带 `stats: {artifacts, chunks, evidences}`。

### `GET /v1/spaces/{space_id}`
查询单个空间详情与统计；不存在返回 404 `space_not_found`。

### `DELETE /v1/spaces/{space_id}`
删除空间（级联删除资产 / 切片 / 证据）。返回 `{"id": "sp_xxx", "deleted": true}`。

### `POST /v1/spaces/{space_id}/documents`
导入一份文档 / 网页快照 / 代码文件。

```json
{
  "uri": "docs/refund.md",
  "title": "退款政策",
  "content": "# 退款政策\n用户在下单后 7 天内可以申请无理由退款。",
  "kind": "document"        // document | web | code
}
```

响应：

```json
{
  "artifact_id": "art_xxx",
  "chunk_count": 3,
  "skipped": false,
  "content_hash": "sha256...",
  "space_id": "sp_xxx",
  "uri": "docs/refund.md"
}
```

- 同一 `uri` 内容哈希未变时 `skipped: true`（不重建切片）；
- 内容变化时删除旧切片与旧证据后重建。

### `POST /v1/spaces/{space_id}/mount-directory`
把本地代码目录批量导入代码空间。

```json
{"directory": "/path/to/repo", "max_files": 200, "extensions": [".py", ".ts"]}
```

响应：`{"root": "...", "files": [{"path": "pkg/mod.py", "artifact_id": "art_xxx", "chunk_count": 1, "skipped": false}], "skipped": [], "count": 12}`。
目录不存在返回 400 `directory_not_found`。

### `POST /v1/spaces/{space_id}/reindex`
手动触发知识空间重新切块与向量重构（保留 `source_artifacts` 原文；旧 evidence 的 `chunk_id` 由外键置空）。
请求体（全部可选）：`{"chunk_size": 800, "chunk_overlap": 100, "artifact_ids": ["art_xxx"]}`。
响应：`{space_id, artifacts, chunks, removed_chunks, skipped, chunk_size, chunk_overlap, details:[{artifact_id, uri, removed_chunks, new_chunks}]}`；
空间不存在返回 404 `space_not_found`。

### `POST /v1/spaces/search`
混合检索（Dense + BM25）。

```json
{"query": "退款多久到账", "space_ids": ["sp_xxx"], "top_k": 5}
```

响应 `hits[]`：`chunk_id / space_id / uri / title / line_start / line_end / score / dense_score / bm25_score / content`。
`space_ids` 为空时在全部空间中检索。

---

## 4. 任务 `/v1/tasks`

### `POST /v1/tasks`
提交任务。

```json
{
  "app_type": "rag",                    // research | coding | rag
  "title": "请假咨询",
  "input_params": {"query": "年假有几天", "space_ids": ["sp_xxx"]},
  "trace_id": "tr_optional",
  "async_mode": false                   // true: 立即返回 task_id，后台执行，用 SSE 跟踪
}
```

- `async_mode=false`：同步执行完成后返回完整 `TaskRead`（含 `output_result` / `citations` / 用量）；
- `async_mode=true`：返回 `{"id", "task_id", "status": "pending", "trace_id"}`。

### `GET /v1/tasks?app_type=&status=&limit=`
列出任务（按 `created_at` 倒序，`limit` 1..200）。

### `GET /v1/tasks/{task_id}`
任务详情：状态、产出、`input_tokens / output_tokens / total_tokens / total_cost_usd / latency_ms / trace_id / error_message / citations[]`。

### `GET /v1/tasks/{task_id}/steps`
任务步骤时序：`step_id / parent_step_id / step_index / step_name / step_type / status / input_payload / output_payload / tokens_used / cost_usd / latency_ms`。

### `GET /v1/tasks/{task_id}/events`
SSE 事件流（`text/event-stream`），见 `docs/reference/sse-protocol.md`。

### `GET /v1/tasks/{task_id}/events/history`
事件历史（SSE 不可用时的轮询回退）：`{"task_id": "...", "events": [{"event", "data", "ts"}]}`。

### `POST /v1/tasks/{task_id}/cancel`
取消处于 `pending / running / waiting_approval` 的任务；终态任务返回 400 `invalid_transition`。

---

## 5. RAG `/v1/apps/rag`

### `POST /v1/apps/rag/query`
跨空间问答。

```json
{
  "query": "退款多久到账",
  "space_ids": ["sp_xxx"],     // 空数组 = 自动语义路由（公共 + 当前租户空间）
  "top_k": 5,
  "tenant_id": "default",
  "async_mode": false
}
```

同步响应：

```json
{
  "task_id": "task_xxx",
  "status": "completed",
  "answer": "- 用户在下单后 7 天内可以申请无理由退款。 [1]",
  "citations": [
    {"id": "cit_xxx", "evidence_id": "ev_xxx", "citation_index": 1, "claim_text": "...", "is_verified": true, "evidence": {"uri": "docs/refund.md", "snippet": "...", "line_start": 1, "line_end": 2}}
  ],
  "usage": {"input_tokens": 35, "output_tokens": 12, "total_tokens": 47, "cost_usd": 0.0, "latency_ms": 23},
  "trace_id": "tr_xxx"
}
```

`async_mode=true` 返回 `{"id", "task_id", "status", "trace_id"}`。

### 会话线程
| 方法 | 端点 | 说明 |
|---|---|---|
| `POST` | `/v1/apps/rag/threads` | 创建线程 `{"title", "selected_space_ids"}` |
| `GET` | `/v1/apps/rag/threads` | 列出线程 |
| `GET` | `/v1/apps/rag/threads/{thread_id}/messages` | 线程消息（不存在 404） |

`POST /v1/apps/rag/query` 可带 `thread_id`：会校验线程存在（404 `thread_not_found`）、在 `space_ids` 为空时沿用线程的 `selected_space_ids`、把最近 10 条历史消息注入上下文，并把本轮 user / assistant 消息写入 `chat_messages`。

---

## 6. Research `/v1/apps/research`

### `POST /v1/apps/research/tasks`
发起 Deep Research 任务。

```json
{
  "topic": "检索增强生成 RAG",
  "max_subquestions": 4,
  "top_k": 3,
  "space_ids": [],
  "snapshot_space_id": "sp_web_xxx",   // 可选：把抓到的网页沉淀到该 web_snapshot 空间
  "fetch_pages": true,
  "async_mode": false
}
```

响应：`TaskRead`（`output_result` 为 Markdown 报告，含 `## 摘要 / ## 分节分析 / ## 结论与建议`）。

### `GET /v1/apps/research/tasks/{task_id}/report`
以 `text/markdown` 导出报告原文（响应头含 `X-Trace-Id`）。非 research 任务返回 400。

---

## 7. Coding `/v1/apps/coding`

### `POST /v1/apps/coding/tasks`
发起 Coding Agent 任务。

```json
{
  "instruction": "修复折扣方向：将 `price * (1 + rate)` 改为 `price * (1 - rate)`",
  "space_ids": ["sp_repo"],
  "files": ["app/discount.py"],
  "workdir": "/path/to/project",
  "test_command": ["pytest", "-q"],
  "top_k": 3,
  "max_fix_rounds": 2,
  "require_approval": true,
  "async_mode": false
}
```

响应：`TaskRead`；有补丁且 `require_approval=true` 时 `status="waiting_approval"`。

输入校验：

- `space_ids` 与 `files` 不能同时为空（400 `missing_files`），避免创建无文件可改的空跑任务；
- `files` 支持代码空间内相对路径；提供 `workdir` 时也支持 workdir 内的绝对路径，服务端会归一化为相对路径；
- workdir 不存在返回 400 `workdir_not_found`，文件越出 workdir 返回 400 `invalid_file_path`；
- 显式 `files` 先从代码空间取原文，取不到时从 `workdir` 本地读取；两边都找不到则任务失败并提示导入空间或检查 workdir。

### `GET /v1/apps/coding/tasks/{task_id}/patches`
补丁列表：`id / file_path / original_code_snippet / modified_code_snippet / unified_diff / sandbox_status / sandbox_output / retry_count / review_status / reviewer_comment`。

### `GET /v1/apps/coding/tasks/{task_id}/files/{file_path}`
预览补丁中某文件的原始与修改后内容。

### `POST /v1/apps/coding/{task_id}/review`
人工审批。

```json
{"action": "approve", "comment": "LGTM"}
```

- `approve` → 任务 `completed`、补丁 `review_status="approved"`；
- `reject` → 任务 `cancelled`、补丁 `review_status="rejected"`；
- 非 `waiting_approval` 状态返回 409 `invalid_state`；非 coding 任务返回 400。
