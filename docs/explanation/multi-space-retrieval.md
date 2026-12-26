# 多知识空间路由与 Dense+BM25 混合重排（Explanation）

> 对应实现：`app_server/core/spaces/`（切片 / 哈希向量 / 混合检索）与
> `app_server/apps/rag/router.py`（空间语义路由）。

---

## 1. 为什么要多知识空间

企业的知识不是一锅粥，而是天然分域、分租户的：

```
平台公共知识（is_public=true）      →  所有租户可见
租户私有空间（tenant_id=tenant_a）  →  仅 tenant_a 可见
代码仓库（code_repo）               →  行号级引用
网页快照（web_snapshot）            →  URL 级引用
```

如果把所有内容混进一个索引，会出现两个问题：**召回噪声**（问售后却召回代码）与**越权**（租户 A 查到租户 B 的制度）。
因此空间是检索的第一道闸门：**先选空间，再检索**。

---

## 2. 空间语义路由（`route_spaces`）

输入：`query` + 候选空间列表（已按租户可见性过滤：`is_public or tenant_id == current`）。

打分公式：

```
score = 0.6 × cosine(embed(query), embed(name + description + keywords + space_type))
      + 0.4 × lexical_overlap(query, 同上文本)
```

- **语义项**：哈希向量余弦，捕捉"退款"与"售后"这类词面不同但语义相近的描述；
- **词面项**：`|query_tokens ∩ text_tokens| / |query_tokens|`，保证空间名/描述直接命中时排序靠前；
- 取 `score > 0.01` 的前 3 个空间；显式传入 `space_ids` 时**跳过路由**，按调用方授权直接检索。

**为什么不用 LLM 做路由？** 多一次 LLM 调用 = 多一份延迟与成本，且路由错误会静默丢召回；
本地向量 + 词面打分是确定性的、可单测的、零成本。当空间数量很大（>50）时可再引入 LLM 路由作为可选项。

---

## 3. 切片：行号对齐 + 重叠

`chunk_text(text, size, overlap)` 的设计目标：

1. **按行累积**到 `size` 字符（默认 800），保留 1-based `line_start / line_end`，
   使代码/文档引用能精确到 `path:line_start-line_end` 或 `L1-L2`；
2. **保留重叠**（默认 100 字符尾巴），避免答案恰好跨在切片边界时被切断；
3. **超长单行**（minified JS / 压缩 JSON）按字符窗口拆成伪行，但**行号映射不变**；
4. `token_count` 用轻量估算（中文按字、英文按 4 字符 1 token），不引入 tokenizer 依赖。

---

## 4. 双路检索

### 4.1 Dense：哈希向量（Hashing Trick）

不依赖外部 embedding 服务，用 `blake2b(token)` 的哈希值决定投影维度与符号：

```python
index = hash(token) % dim          # dim 默认 256
sign  = +1 / -1                     # 由哈希最高位决定
vector[index] += sign
最后做 L2 归一化
```

优点：零依赖、确定性、毫秒级、可离线单测；缺点：无真正的语义泛化（同义词语义相似度弱），
因此必须与 BM25 互补。`BOUNDARY.md` 把向量存储列为可替换项（Chroma / LanceDB / 哈希向量），
MVP 选哈希向量以满足「本地零外部服务启动」的硬约束。

### 4.2 Sparse：BM25

标准公式，按空间内切片集合统计文档频率：

```
score = Σ_t idf(t) · tf(t,d)·(k1+1) / (tf(t,d) + k1·(1 - b + b·|d|/avgdl))
idf(t) = ln(1 + (N - df(t) + 0.5) / (df(t) + 0.5))
```

- `k1=1.5`、`b=0.75` 可配置（`AICODING_BM25_K1` / `AICODING_BM25_B`）；
- 中文分词采用**单字 + 二元组**：单字保证召回（"退款"能命中"退款政策"），
  二元组提升区分度（"退款" vs "退货"）；
- 文档频率在同一批候选切片内统计，不跨空间分摊 idf（避免小空间被大空间淹没）。

### 4.3 融合

```
dense_norm = minmax(dense_scores)
bm25_norm  = minmax(bm25_scores)
fused      = 0.5 × dense_norm + 0.5 × bm25_norm
```

- 两路各自 min-max 归一化，消除量纲差异（余弦在 0~1，BM25 无上界）；
- **双路都为 0 的切片直接丢弃**（`dense_score <= 0.0001 and bm25_score <= 0.0001`），
  避免无关切片进入证据池污染 Prompt；
- 按 `fused` 倒序取 `top_k`（默认 6，请求可覆盖）。

---

## 5. 检索 → 证据 → 引用

```
RetrievedChunk
  ├─ dense_score / bm25_score / score        （可解释的排序依据）
  └─ to_evidence() → EvidenceItem
        source_type = "code_file"（kind=code） 或 "doc_chunk"
        snippet     = chunk.content            （原文，不经模型改写）
        uri / line_start / line_end            （可追溯定位）
        confidence  = 融合得分
```

证据随后进入 `EvidenceCollector` 获得稳定角标 `[n]`，并被渲染进提示词证据段，
最终由 `Verifier` 校验引用真实性（详见 `hallucination-and-citation.md`）。

---

## 6. 增量与隔离

- **增量入库**：`ingest_document` 按 `(space_id, uri)` 查已有 artifact，
  内容 `sha256` 未变直接返回 `skipped=true`；变化则删除旧切片与旧证据后重建，避免脏引用；
- **空间隔离**：`search(space_ids, query)` 只在传入空间集合内检索；
  RAG Profile 的自动路由候选集强制过滤 `is_public or tenant_id == current`；
- **内容哈希**同时写入切片 `metadata.content_hash`，便于后续做引用一致性审计。

---

## 7. 可调参数与取舍

| 参数 | 默认 | 影响 |
|---|---|---|
| `chunk_size` | 800 字符 | 越小定位越精确，但上下文越碎 |
| `chunk_overlap` | 100 字符 | 越大跨边界连续性越好，索引体积越大 |
| `embedding_dim` | 256 | 越大哈希冲突越少，内存/计算越高 |
| `retrieval_top_k` | 6 | 越大召回越全，Prompt 越长、噪声越多 |
| `bm25_k1` / `bm25_b` | 1.5 / 0.75 | 标准经验值，一般无需调整 |

**已知边界**：哈希向量不具备真正的语义泛化；若后续需要跨语言/同义检索，
只需替换 `embeddings.embed_text()` 为外部 embedding 调用，`SpaceEngine.search()` 的融合逻辑无需改动。
