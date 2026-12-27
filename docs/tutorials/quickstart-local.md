# 5 分钟本地快速上手（Quickstart）

> 目标：用内置 Mock 模型 + 共享 PostgreSQL 快速跑通 **空间导入 → RAG 问答 → Deep Research → Coding Agent 审批**。
> 任务编排已统一委托 L3 工作流引擎（需先启动 L3；Coding 测试沙箱需启动 L2 `test_runner` MCP）。
> 一键联调推荐直接使用仓库根目录 `./scripts/up.sh`（拉起 L0–L4）。

---

## 1. 启动后端（:8400）

```bash
cd L4-application-knowledge

# 首次：创建虚拟环境并安装依赖
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 离线演示模式（不依赖 L1/L2/L3）
export AICODING_LLM_MODE=mock
export AICODING_SEARCH_PROVIDER=local

python -m app_server serve
# 或：uvicorn app_server.api.app:app --host 0.0.0.0 --port 8400
```

验证：

```bash
curl http://127.0.0.1:8400/healthz
# {"status":"ok"}
```

---

## 2. 启动前端工作台（:8080）

```bash
cd web
npm install
npm run dev
```

浏览器打开 `http://localhost:8080`，顶部会显示 `模型模式 mock`。

---

## 3. 创建知识空间并导入文档

界面：切到「**空间管理**」Tab → 填名称「客服知识库」、类型 `document`、勾选公共 → 创建 →
选中该空间，填写 URI `docs/refund.md`、正文「用户在下单后 7 天内可申请退款」→ 上传。

命令行等价：

```bash
SPACE=$(curl -s -X POST http://127.0.0.1:8400/v1/spaces \
  -H 'Content-Type: application/json' \
  -d '{"name":"客服知识库","space_type":"document","is_public":true}' | python3 -c "import json,sys;print(json.load(sys.stdin)['id'])")

curl -s -X POST "http://127.0.0.1:8400/v1/spaces/$SPACE/documents" \
  -H 'Content-Type: application/json' \
  -d '{"uri":"docs/refund.md","title":"退款政策","content":"# 退款政策\n用户在下单后 7 天内可以申请无理由退款。退款将在 3 个工作日内原路返回。"}'
```

---

## 4. 跑通三大应用

### 4.1 Multi-Space RAG

界面：切到「Multi-Space RAG」→ 勾选空间 → 输入「退款多久到账」→ 提问。
观察：右侧步骤时间线（空间路由 → 混合检索 → 生成回答 → 反幻觉校验）、顶部成本看板、
回答里的 `[1]` 角标；点击 `[1]` 右侧滑出证据抽屉，显示原文快照与行号 `L1-L2`。

### 4.2 Deep Research

界面：切到「Deep Research」→ 先准备一个 `web_snapshot` 空间并导入网页正文（或配置 `AICODING_SEARCH_PROVIDER=duckduckgo` 联网）→
输入主题 → 开始研究。观察：子问题树（Q1/Q2/…）、报告 `## 摘要 / ## 分节分析 / ## 结论与建议`、引用角标、导出 Markdown 报告。

### 4.3 Coding Agent

界面：切到「Coding Agent」→ 勾选 `code_repo` 空间 → 填写指令与文件 → 「生成补丁并验证」。
观察：Unified Diff（`- 旧行` / `+ 新行`）、沙箱 `passed`、任务状态 `waiting_approval` →
点击「批准合并」→ 任务变 `completed`。

---

## 5. 验证 Trace 与数据落盘

```bash
ls -la traces/trace.jsonl          # 全链路 Trace JSONL
grep '"layer": "L4"' traces/trace.jsonl | tail -3
psql "$AICODING_L4_DATABASE_URL" -c '\dt l4.*'   # PostgreSQL l4 schema 表
```

---

## 6. 切换到真实 L1 模型网关

```bash
export AICODING_LLM_MODE=l1
export AICODING_GATEWAY_URL=http://127.0.0.1:8100/v1
export AICODING_GATEWAY_KEY=sk-your-key
export AICODING_DEFAULT_MODEL=qwen3-0.6b
python -m app_server serve
```

此时所有模型调用走 L1 网关（OpenAI 兼容协议），用量与成本由 L1 记账，
L4 侧按 `AICODING_PRICE_INPUT_PER_1M_USD` / `AICODING_PRICE_OUTPUT_PER_1M_USD` 折算本地成本。

---

## 7. 运行测试

```bash
.venv/bin/python -m pytest -q
# 75 passed
```
