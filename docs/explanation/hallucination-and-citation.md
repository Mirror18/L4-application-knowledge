# 反幻觉证据溯源设计机制（Explanation）

> 目标：让「模型输出的每一条引用都能追到真实原文」，从数据结构、生成约束、二阶校验三层同时发力。

---

## 1. 问题：大模型会编造来源

在 RAG 与 Research 场景中，模型常见三类幻觉：

| 幻觉类型 | 例子 | 危害 |
|---|---|---|
| 编造引用编号 | 证据只有 `[1]`，模型输出 `[7]` | 用户点击后无对应来源 |
| 编造来源 URL | 凭空给出 `https://fake.example/paper` | 误导决策、损害可信度 |
| 越界行号引用 | 证据只有 `L10-L11`，模型写 `src/app.py:50-60` | 代码定位错误 |

只在 Prompt 里写「不要编造」并不可靠——必须**在结构上让编造无处可藏**。

---

## 2. 三层防线

### 第一层：不可篡改的证据池（数据层）

- 证据由**检索器/抓取器/切片器**直接产出：`RetrievedChunk.to_evidence()` 把切片正文原样作为 `snippet`；
  网页证据来自 `WebSearcher.fetch_page()` 提取的正文；代码证据来自 `ArtifactRow.raw_content`。
- `EvidenceCollector.add()` 遇到已存在的 `id` **直接返回既有条目，不更新 `snippet`**；
  `EvidenceRepository` 没有任何 `update_evidence` 方法——从数据访问层杜绝改写。
- 数据库层再加一道：评测与单测断言 `evidences.snippet == chunks.content`（逐字一致）。

### 第二层：生成约束（Prompt 契约）

- 证据注入提示词的格式固定为：

```
[1] (docs/refund.md) 用户在下单后 7 天内可以申请无理由退款。…
[2] (https://example.org/rag) 检索增强生成通过外部知识检索提升…
```

- System Prompt 明确要求：只能依据证据回答、每条事实性结论后紧跟 `[序号]`、角标必须来自证据列表、
  证据不足要明说、禁止编造编号/URL/行号。
- `RAG` 无证据时**直接跳过 LLM 调用**并返回固定话术，避免模型凭记忆作答。

### 第三层：二阶校验（Verifier）

`Verifier.verify_citations(text, evidence_pool)` 在文本生成后做三项检查：

1. **角标存在性**：文本中每个 `[n]` 必须能在证据池找到序号为 `n` 的证据，否则记为
   `unverified_indices`（`reason=evidence_not_found`）；
2. **代码行号范围**：文本中 `path:line_start-line_end` 形式若对应 `code_file` 证据，
   行号必须落在证据真实 `line_start..line_end` 内，否则记入 `invalid_code_refs`
   （`reason=line_range_out_of_evidence`）；纯路径提及与无同名证据的路径不报错（避免误报）；
3. **未使用证据**：证据池中存在但未被引用的条目记入 `unused_indices`（仅提示，不算错误）。

`Verifier.sanitize()` 进一步把未验证角标替换为 `[未验证]`，
`append_unverified_marker()` 在文末用 `#7` 形式（而非 `[7]`）提示未验证编号——
**用 `#` 是为了不再产生可被误认为有效引用的角标**。

---

## 3. 引用编号的稳定性

- `EvidenceCollector` 同时维护 `_by_id`（`ev_xxx` 全局 ID）与 `_by_index`（`1..n` 任务内角标）；
- 默认按加入顺序分配角标，也支持 `add(item, citation_index=n)` 显式指定（跨步骤合并证据池时保持编号）；
- 落库时 `task_citations` 保存 `(task_id, citation_index, evidence_id, claim_text, is_verified)`，
  其中 `claim_text` 由 `_claim_for()` 取该角标所在行（截断 200 字），供前端展示「这条引用支持了哪句话」。

---

## 4. 前端可追溯体验

- `MarkdownView` 把文本按 `[n]` 切分为可点击角标（`button.citation-badge`）；
- 点击调用 `openCitation(n)` 打开 `EvidenceDrawer`，展示：
  来源类型（网页快照 / 代码文件 / 文档切片）、URI（网页可点开）、标题、行号范围、置信度、
  对应论断原文、以及**深色代码块里的原文快照**；
- 未验证引用用琥珀色徽章标记；若角标在证据池中不存在，抽屉显示「该引用没有对应的证据记录」。

---

## 5. 取舍与已知边界

| 取舍 | 说明 |
|---|---|
| 只校验「角标是否存在 + 代码行号范围」，不做语义蕴含判断 | 语义一致性需要 LLM-as-judge，成本高且不稳定；MVP 先保证**可追溯**（引用必真实），语义由 Prompt 与人工审阅兜底 |
| 纯文本里的 URL 不校验 | 证据的 `uri` 是结构化的，模型正文里的自由文本 URL 不参与引用体系；要引用必须带 `[n]` 角标 |
| 校验失败不阻断输出 | 保留报告可读性，用 `[未验证]` 与 `is_verified=false` 明确标注，由用户判断 |
| 证据置信度是检索融合分 | `confidence = 融合得分`（0~1），不是模型自评；同一证据重复加入不更新 |

---

## 6. 验证证据

| 验证 | 位置 |
|---|---|
| 证据池序号稳定、重复 ID 不覆盖原文 | `tests/test_evidence.py::test_collector_assigns_stable_indices_and_does_not_overwrite` |
| 编造角标识别为 unverified | `tests/test_evidence.py::test_verifier_flags_fabricated_citation` |
| 代码行号越界识别 | `tests/test_evidence.py::test_verifier_checks_code_line_range` |
| 净化后无伪造角标 | `tests/test_rag_profile.py::test_rag_profile_flags_fabricated_citation` |
| 端到端引用与库内切片逐字一致 | `tests/test_e2e_profiles.py::test_evidence_spot_check_all_citations_traceable` |
| 15 条评测中 21 条引用三重校验通过 | `docs/eval/l1/eval-report.md` |
