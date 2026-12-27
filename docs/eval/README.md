# 端到端场景评测说明（Evaluation Guide）

本目录存放 `scripts/eval_e2e.py` 生成的端到端评测报告，用于验证 `BOUNDARY.md` 的
「端到端功能」「证据与反幻觉」「计量透明」验收标准。

## 1. 运行方式

```bash
# Mock 模式（离线、确定性、秒级）
.venv/bin/python -m scripts.eval_e2e --mode mock --out docs/eval

# 真实 L1 模型网关（OpenAI 兼容，需 L1 可达 + 有效 Key）
export AICODING_GATEWAY_KEY=sk-your-key
export AICODING_DEFAULT_MODEL=qwen3-0.6b
.venv/bin/python -m scripts.eval_e2e --mode l1 --out docs/eval/l1
```

退出码：0 表示全部用例通过，非 0 表示存在失败用例（可用于 CI 门禁）。

## 2. 用例设计（15 条）

| 类别 | 用例 | 验证点 |
|---|---|---|
| `rag` | rag-01 ~ rag-04 | 任务完成、回答含关键词、引用角标、证据在数据库可追溯（snippet/uri/切片三重一致）、租户空间隔离 |
| `rag` | rag-05 | 无证据时安全降级：返回「未找到相关依据」且不产生任何引用 |
| `research` | res-01 ~ res-04 | 报告结构（摘要/结论）、引用均为 `web_url`、证据可追溯、步骤含 planning/retrieval/verification |
| `coding` | code-01 ~ code-03 | 任务进入 `waiting_approval`、补丁落库、沙箱 `passed`、Diff 含增删行、approve 后任务 `completed` 且补丁 `approved` |
| `anti_hallucination` | ah-01 | 编造引用编号 `[9]` 被识别为 unverified，净化后替换为 `[未验证]` |
| `anti_hallucination` | ah-02 | 代码行号越界（`src/app.py:50-60` 超出证据 `L10-L11`）被识别；合法范围通过 |
| `anti_hallucination` | ah-03 | 端到端抽查：引用证据的 `snippet` 与库内 `chunks.content` 逐字一致 |

## 3. 评测结果

| 模式 | 通过/总数 | 通过率 | 总耗时 | 总 Tokens | 引用总数 | 报告 |
|---|---:|---:|---:|---:|---:|---|
| `mock`（离线） | 15/15 | 100.0% | 1.2 s | 2,553 | 31 | [`eval-report.md`](eval-report.md) |
| `l1`（真实 L1 + qwen3-0.6b） | 15/15 | 100.0% | 232.4 s | 11,659 | 21 | [`l1/eval-report.md`](l1/eval-report.md) |

分类通过率（两种模式均全部通过）：

| 类别 | 用例数 | 通过 |
|---|---:|---:|
| rag | 5 | 5 |
| research | 4 | 4 |
| coding | 3 | 3 |
| anti_hallucination | 3 | 3 |

> 真实 L1 模式下 Research 单条用例耗时 40–50s，因为 qwen3-0.6b 的
> `reasoning_content` 会消耗大量 completion tokens（每轮调用都需生成思考过程）。
> Mock 模式耗时 ~1.2s，适合 CI 与本地快速回归。

## 4. 引用抽查说明（对应 BOUNDARY 验收「抽查 20 条引用 100% 真实」）

评测脚本在 `_verify_citations_in_db()` 中对**每条**引用做三重重合校验（而非抽查）：

1. `task_citations.evidence_id` 在 `evidences` 表中存在；
2. 该证据的 `snippet` 与 `uri` 与任务详情返回的 `citation.evidence` 完全一致；
3. 若证据关联 `chunk_id`，则 `evidences.snippet` 必须逐字等于 `chunks.content`（不可篡改证明）。

`l1` 模式共产生 21 条引用，全部通过三重重合校验（`evidence_traceable_in_db = true`）。

## 5. 环境与依赖

- L1 网关（`:8100`）需可达且 `AICODING_GATEWAY_KEY` 有效；
- 本仓库不包含 L0/L1/L2/L3 源码，评测脚本默认 `search_provider=local`（用本地
  `web_snapshot` 空间语料，不依赖外网）；联网搜索可用 `AICODING_SEARCH_PROVIDER=duckduckgo` 验证；
- Coding 用例的测试沙箱已统一委托 L2（`test_runner` MCP 工具）；离线评测脚本使用内容判定替身。
