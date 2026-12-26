# 如何挂载代码仓库供 Coding Agent 自主修改（How-to）

> 目标：把一个本地代码仓库挂载为 `code_repo` 空间，让 Coding Agent 能检索文件、生成 Unified Diff、
> 在沙箱中跑测试并根据报错自我修正，最后交由人工审批。

---

## 1. 创建代码空间并挂载目录

**界面**：「空间管理」→ 创建空间（类型 `code_repo`）→ 在「挂载本地代码目录」填目录路径 → 「挂载」。

**API**：

```bash
# 1) 创建 code_repo 空间
REPO_SPACE=$(curl -s -X POST http://127.0.0.1:8400/v1/spaces \
  -H 'Content-Type: application/json' \
  -d '{"name":"my-repo","space_type":"code_repo","description":"后端服务源码"}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")

# 2) 挂载本地目录（默认最多 200 个文件，单文件 ≤ 400KB）
curl -s -X POST "http://127.0.0.1:8400/v1/spaces/$REPO_SPACE/mount-directory" \
  -H 'Content-Type: application/json' \
  -d '{"directory": "/path/to/your/repo", "max_files": 200}'
```

响应：`{"count": N, "files": [{"path": "app/main.py", "chunk_count": 1, ...}], "skipped": []}`。

- 默认只导入常见代码/文本扩展名（`.py .js .ts .vue .java .go .rs .md .yaml .json ...`）；
- 自动跳过隐藏目录（`.git` 等）、二进制文件与超大文件；
- 切片保留 `line_start / line_end`，因此引用可精确到 `path:line_start-line_end`。

---

## 2. 提交 Coding 任务

**界面**：「Coding Agent」Tab → 勾选代码空间 → 填修改要求 → （可选）填指定文件与沙箱工作目录 →
「生成补丁并验证」。

**API**：

```bash
curl -s -X POST http://127.0.0.1:8400/v1/apps/coding/tasks \
  -H 'Content-Type: application/json' \
  -d "{
    \"instruction\": \"修复折扣方向：将 \`price * (1 + rate)\` 改为 \`price * (1 - rate)\`\",
    \"space_ids\": [\"$REPO_SPACE\"],
    \"files\": [\"app/discount.py\"],
    \"workdir\": \"/path/to/your/repo\",
    \"max_fix_rounds\": 2,
    \"require_approval\": true
  }"
```

请求参数说明：

| 参数 | 说明 |
|---|---|
| `instruction` | 修改要求（必填）。写清「把 A 改成 B」最有效 |
| `space_ids` | 代码空间列表；不传 `files` 时按 `instruction` 做混合检索定位文件 |
| `files` | 显式指定要改的文件（相对路径，与 `workdir` 内路径一致） |
| `workdir` | 沙箱工作目录（本地子进程沙箱的 `cwd`）；不传则跳过沙箱测试 |
| `test_command` | 测试命令，默认 `["pytest", "-q"]` |
| `max_fix_rounds` | 沙箱失败后最多重试修正的轮数（默认 2） |
| `require_approval` | 是否挂起等待人工审批（默认 `true`） |

响应：`TaskRead`；有补丁且需要审批时 `status = "waiting_approval"`。

---

## 3. 查看 Diff 与沙箱结果

```bash
TASK=task_xxx
curl -s "http://127.0.0.1:8400/v1/apps/coding/tasks/$TASK/patches" | python3 -m json.tool

# 预览某文件的原始/修改后内容
curl -s "http://127.0.0.1:8400/v1/apps/coding/tasks/$TASK/files/app/discount.py" | python3 -m json.tool
```

补丁字段：`unified_diff`、`original_code_snippet`、`modified_code_snippet`、
`sandbox_status`（`passed/failed/skipped`）、`sandbox_output`、`retry_count`、`review_status`。

---

## 4. 人工审批

**界面**：Diff 卡片里点「批准合并」或「拒绝」。

**API**：

```bash
# 批准 → 任务 completed，补丁 review_status=approved
curl -s -X POST "http://127.0.0.1:8400/v1/apps/coding/$TASK/review" \
  -H 'Content-Type: application/json' \
  -d '{"action":"approve","comment":"LGTM"}'

# 拒绝 → 任务 cancelled，补丁 review_status=rejected
curl -s -X POST "http://127.0.0.1:8400/v1/apps/coding/$TASK/review" \
  -H 'Content-Type: application/json' \
  -d '{"action":"reject","comment":"方案不对"}'
```

> **注意**：审批只更新任务与补丁状态，**不会自动 git commit**；
> 沙箱工作目录里的文件在「沙箱测试」阶段已被写入修改后的内容，合并/回滚请按团队流程处理。

---

## 5. 沙箱模式

| 模式 | 配置 | 说明 |
|---|---|---|
| 本地子进程（默认） | `AICODING_SANDBOX_MODE=local` | 在 `workdir` 执行 `pytest -q`，命令白名单仅 `pytest/python/python3/unittest`，参数禁止 shell 元字符与 `..`，超时 60s，输出截断 8000 字符 |
| L2 Agent 运行时 | `AICODING_SANDBOX_MODE=l2` | 委托 `POST /v1/runs` 执行测试；L2 不可用时降级为 `skipped` |

---

## 6. 常见问题

| 现象 | 原因 | 解决 |
|---|---|---|
| `未检索到可修改的代码文件` | 空间为空或检索无命中 | 确认已挂载目录，或显式传 `files` |
| `沙箱测试：skipped` | 未传 `workdir` 或目录不存在 | 传绝对路径 `workdir` |
| 沙箱 `failed` 且重试仍失败 | 指令不明确或模型改错位置 | 在指令里写清「将 `旧` 改为 `新`」；或先看 `sandbox_output` 定位 |
| 修改写到了错误路径 | `files` 与 `workdir` 下实际路径不一致 | 保持 `files` 为相对 `workdir` 的路径 |
| 审批返回 409 | 任务不在 `waiting_approval` | 先 `GET /v1/tasks/{id}` 确认状态 |
