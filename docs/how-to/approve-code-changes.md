# 如何人工审查与合并代码变更（How-to）

> 目标：在 Web 工作台上比对 Coding Agent 生成的 Unified Diff，提交人工审批（approve / reject），
> 并按团队流程把修改合并到仓库。

---

## 1. 审批前：确认任务处于等待状态

Coding 任务在生成补丁且 `require_approval=true` 时会停在 `waiting_approval`：

```bash
curl -s http://127.0.0.1:8400/v1/tasks/$TASK | python3 -c "import json,sys; d=json.load(sys.stdin); print(d['status'])"
# waiting_approval
```

界面：「Coding Agent」Tab 的任务状态徽章显示 `waiting_approval`，下方「代码补丁与人工审批」卡片出现
「批准合并 / 拒绝」按钮。

---

## 2. 审查 Diff（界面）

1. 在补丁卡片点「展开 Diff」，查看 unified diff：
   - `--- a/<path>` / `+++ b/<path>`：修改前后的文件路径；
   - `@@ -old_start,old_count +new_start,new_count @@`：hunk 定位；
   - `- 旧行`（红）/ `+ 新行`（绿）/ 上下文行（灰）。
2. 查看「沙箱输出」：`pytest` 的通过/失败摘要（`1 passed in 0.01s` 等）；
3. 补丁卡片上的徽章：`沙箱 passed/failed/skipped`、`审批 pending/approved/rejected`、`重试 N 轮`。

---

## 3. 审查 Diff（API）

```bash
# 补丁列表
curl -s http://127.0.0.1:8400/v1/apps/coding/tasks/$TASK/patches | python3 -m json.tool

# 单文件原始/修改后内容
curl -s http://127.0.0.1:8400/v1/apps/coding/tasks/$TASK/files/app/discount.py | python3 -m json.tool
```

也可在「证据抽屉」里点击 `[1]` 查看 `code_file` 证据：`uri=app/discount.py`、
`line_start=1`、`line_end=<原始行数>`、`snippet=<修改前原文>`。

---

## 4. 提交审批

**界面**：在审批意见输入框写可选意见 → 点「批准合并」或「拒绝」。

**API**：

```bash
# 批准
curl -s -X POST "http://127.0.0.1:8400/v1/apps/coding/$TASK/review" \
  -H 'Content-Type: application/json' \
  -d '{"action":"approve","comment":"修复正确"}'

# 拒绝
curl -s -X POST "http://127.0.0.1:8400/v1/apps/coding/$TASK/review" \
  -H 'Content-Type: application/json' \
  -d '{"action":"reject","comment":"方向不对"}'
```

状态变化：

| 动作 | 任务状态 | 补丁 `review_status` | 补丁 `reviewer_comment` |
|---|---|---|---|
| `approve` | `completed` | `approved` | 传入的 `comment` |
| `reject` | `cancelled` | `rejected` | 传入的 `comment` |

响应示例：`{"task_id": "...", "status": "completed", "review_status": "approved", "comment": "修复正确"}`。

错误码：

| 状态码 | 场景 |
|---|---|
| 404 `task_not_found` | 任务不存在 |
| 400 `invalid_app_type` | 任务不是 coding 类型 |
| 409 `invalid_state` | 任务不在 `waiting_approval`（例如重复审批） |

---

## 5. 合并到仓库

> L4 的审批**不会自动执行 git commit**：它只更新任务与补丁状态，并广播 `approval_result` / `done` 事件。
> 沙箱工作目录（`workdir`）里的文件在「沙箱测试」阶段已被写入修改后的内容。

推荐合并流程：

```bash
cd /path/to/your/repo

# 1) 确认沙箱改动与 diff 一致
git diff

# 2) 在分支上提交（示例）
git checkout -b l4/patch-$TASK
git add -A
git commit -m "fix: apply L4 coding agent patch ($TASK)"

# 3) 推送并走 MR/PR 评审
git push origin l4/patch-$TASK
```

若需要把补丁应用到**另一份**干净仓库（而不是沙箱 `workdir`），可导出 diff 后用 `git apply`：

```bash
curl -s "http://127.0.0.1:8400/v1/apps/coding/tasks/$TASK/patches" \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['patches'][0]['unified_diff'])" \
  > /tmp/patch.diff
git apply --check /tmp/patch.diff && git apply /tmp/patch.diff
```

---

## 6. 常见问题

| 现象 | 原因 | 解决 |
|---|---|---|
| 看不到「批准合并」按钮 | 任务不需要审批（`require_approval=false`）或没有产生补丁 | 确认 `patches` 非空且任务为 `waiting_approval` |
| 审批后状态没变 | 前端未刷新 | 审批接口返回后会自动刷新；也可手动 `GET /v1/tasks/{id}` |
| `git apply` 失败 | 补丁基于沙箱 `workdir` 的原始内容，目标仓库内容不一致 | 在 `workdir` 内直接 `git diff` 提交，或先把目标文件对齐 |
| 拒绝后想重试 | 拒绝把任务置为 `cancelled` | 重新发起一个 Coding 任务 |
