# 如何导入与管理多知识空间（How-to）

> 目标：把本地 PDF/Markdown/TXT 等文档导入知识空间并建立混合检索索引，供 Multi-Space RAG 使用。

---

## 1. 创建知识空间

**界面**：切到「空间管理」Tab → 填名称、类型 `document`、描述（用于语义路由）、是否公共 → 「创建空间」。

**API**：

```bash
curl -X POST http://127.0.0.1:8400/v1/spaces \
  -H 'Content-Type: application/json' \
  -d '{
    "name": "客服知识库",
    "space_type": "document",
    "description": "退款、发票、售后等客服文档",
    "tenant_id": "default",
    "is_public": true
  }'
```

记下返回的 `id`（形如 `sp_xxx`）。

> **提示**：`description` 会参与空间语义路由打分，写清该空间的主题关键词能显著提升自动路由准确率。

---

## 2. 导入文档

### 2.1 单篇文档（界面）

「空间管理」→ 选中目标空间 → 填写 URI（如 `docs/refund.md`）、标题、正文 → 「上传文档并建索引」。
成功提示「已入库，生成 N 个切片」。

### 2.2 单篇文档（API）

```bash
SPACE=sp_xxx
curl -X POST "http://127.0.0.1:8400/v1/spaces/$SPACE/documents" \
  -H 'Content-Type: application/json' \
  -d '{
    "uri": "docs/refund.md",
    "title": "退款政策",
    "content": "# 退款政策\n用户在下单后 7 天内可以申请无理由退款。退款将在 3 个工作日内原路返回。",
    "kind": "document"
  }'
```

响应字段：`artifact_id`、`chunk_count`、`skipped`、`content_hash`。

### 2.3 批量导入本地文件（脚本）

对本地 PDF/Markdown/TXT 目录，先用脚本抽取文本再逐篇调用上面的接口：

```bash
python3 - <<'PY'
import json, pathlib, urllib.request

SPACE = "sp_xxx"
BASE = "http://127.0.0.1:8400"
root = pathlib.Path("./my_docs")

for path in sorted(root.rglob("*")):
    if path.suffix.lower() not in {".md", ".txt", ".py", ".json", ".csv"}:
        continue          # PDF 请先用 pdftotext / PyPDF2 抽取为 .txt
    content = path.read_text(encoding="utf-8", errors="ignore")
    if not content.strip():
        continue
    payload = {
        "uri": path.relative_to(root).as_posix(),
        "title": path.name,
        "content": content,
        "kind": "document",
    }
    req = urllib.request.Request(
        f"{BASE}/v1/spaces/{SPACE}/documents",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req) as resp:
        result = json.loads(resp.read())
    print(f"{payload['uri']}: chunks={result['chunk_count']} skipped={result['skipped']}")
PY
```

> 空间 `config` 可覆盖切片参数：创建空间时传 `{"chunk_size": 500, "chunk_overlap": 80}`。

---

## 3. 验证索引与检索

```bash
# 查看空间统计（资产 / 切片 / 证据）
curl http://127.0.0.1:8400/v1/spaces/$SPACE

# 混合检索（Dense + BM25）
curl -X POST http://127.0.0.1:8400/v1/spaces/search \
  -H 'Content-Type: application/json' \
  -d "{\"query\":\"退款多久到账\",\"space_ids\":[\"$SPACE\"],\"top_k\":5}"
```

返回 `hits[]` 中每条含 `uri / line_start / line_end / score / dense_score / bm25_score / content`。

---

## 4. 增量更新与删除

| 操作 | 行为 |
|---|---|
| 同 `uri` 重复导入且内容未变 | 返回 `skipped: true`，不重建切片 |
| 同 `uri` 重复导入且内容已变 | 删除旧切片与旧证据 → 按新内容重建 |
| 删除空间 | `DELETE /v1/spaces/{id}`，级联删除资产/切片/证据 |

```bash
curl -X DELETE http://127.0.0.1:8400/v1/spaces/$SPACE
```

---

## 5. 多租户隔离约定

- `is_public=true` 的空间对所有租户可见；私有空间仅 `tenant_id` 相同的租户可见；
- RAG 自动路由（不传 `space_ids`）时，候选集 = `is_public or tenant_id == current`，
  当前租户取自请求的 `tenant_id`（默认 `default`）；
- 显式传 `space_ids` 时按调用方授权处理，不做额外过滤。

---

## 6. 常见问题

| 现象 | 原因 | 解决 |
|---|---|---|
| 检索没有命中 | 文档未切片（内容为空白）或查询与内容无共同词 | 确认 `chunk_count > 0`；换更贴近原文的问法 |
| 中文查询召回差 | 分词为单字+二元组 | 把关键术语写进文档正文，或调大 `top_k` |
| 上传返回 `skipped: true` | 同 URI 内容哈希未变 | 正常行为；如需重建先改内容或删除空间 |
| 自动路由选错空间 | 空间 `description` 不清晰 | 在 `description` 里补充主题关键词，或显式传 `space_ids` |
| 切片过大/过小 | 默认 800 字符 | 创建空间时用 `config.chunk_size` 调整 |
