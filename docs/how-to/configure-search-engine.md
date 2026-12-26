# 如何配置外部搜索引擎（How-to）

> 目标：为 Deep Research Profile 配置搜索后端，控制是走真实联网搜索还是只用本地网页快照空间。

---

## 1. 三种搜索提供者

通过环境变量 `AICODING_SEARCH_PROVIDER` 控制：

| 取值 | 行为 | 适用场景 |
|---|---|---|
| `local` | 只从本地 `web_snapshot` 空间检索已抓取的网页 | 离线演示、CI、内网评测 |
| `duckduckgo` | 调用 DuckDuckGo HTML 端点搜索并抓取网页正文 | 真实联网调研（无需 API Key） |
| `auto`（默认） | 先试 `duckduckgo`，异常或结果为空时回退 `local` | 通用：有网用网，无网兜底 |

---

## 2. 配置方式

```bash
# 本地开发
export AICODING_SEARCH_PROVIDER=duckduckgo
python -m app_server serve

# Docker Compose（.env）
AICODING_SEARCH_PROVIDER=auto

# docker run
docker run -e AICODING_SEARCH_PROVIDER=duckduckgo ...
```

---

## 3. 联网搜索（DuckDuckGo）

- 端点：`https://html.duckduckgo.com/html/?q=<query>`，无需 API Key；
- 解析结果页的 `result__a`（链接+标题）与 `result__snippet`（摘要），
  跳转链接 `/l/?uddg=<encoded>` 会还原为真实 URL；
- 对每条结果调用 `fetch_page()` 抓取正文，用标准库 `html.parser` 提取文本
  （丢弃 `script/style/noscript/svg/head/nav/footer/form`，块级标签换行，保留 `<title>`）；
- 抓取限制：

| 变量 | 默认 | 说明 |
|---|---|---|
| `AICODING_WEB_FETCH_TIMEOUT` | `15.0` | 单页抓取超时（秒） |
| `AICODING_WEB_FETCH_MAX_BYTES` | `2000000` | 响应最大字节数 |
| `AICODING_WEB_FETCH_MAX_CHARS` | `20000` | 正文最大字符数（超出截断） |

单页抓取失败不中断研究：保留搜索摘要作为证据内容，错误记入 `WebSearchResult.errors`。

---

## 4. 本地快照（离线语料）

1. 创建 `web_snapshot` 空间：

```bash
WEB_SPACE=$(curl -s -X POST http://127.0.0.1:8400/v1/spaces \
  -H 'Content-Type: application/json' \
  -d '{"name":"网络快照库","space_type":"web_snapshot","is_public":true}' \
  | python3 -c "import json,sys; print(json.load(sys.stdin)['id'])")
```

2. 导入网页正文（`kind: "web"`）：

```bash
curl -s -X POST "http://127.0.0.1:8400/v1/spaces/$WEB_SPACE/documents" \
  -H 'Content-Type: application/json' \
  -d '{"uri":"https://example.org/rag","title":"RAG 技术综述","kind":"web",
       "content":"检索增强生成（RAG）通过外部知识检索提升大模型回答准确性。..."}'
```

3. 发起研究任务（`search_provider=local` 或 `auto` 且联网失败时都会命中该空间）：

```bash
curl -s -X POST http://127.0.0.1:8400/v1/apps/research/tasks \
  -H 'Content-Type: application/json' \
  -d '{"topic":"检索增强生成 RAG","max_subquestions":3}'
```

---

## 5. 让抓到的网页自动沉淀为快照

发起研究时传 `snapshot_space_id`，抓取到的网页正文会自动 `ingest_document(kind="web")` 写入该空间，
供后续任务复用（也是离线演示的语料来源）：

```bash
curl -s -X POST http://127.0.0.1:8400/v1/apps/research/tasks \
  -H 'Content-Type: application/json' \
  -d "{\"topic\":\"向量数据库选型\",\"snapshot_space_id\":\"$WEB_SPACE\"}"
```

界面：「Deep Research」Tab 的「网页快照沉淀空间（可选）」下拉选择该空间。

---

## 6. 验证与排查

```bash
# 查看当前搜索提供者
curl -s http://127.0.0.1:8400/v1/system/info | python3 -c "import json,sys; print(json.load(sys.stdin)['search_provider'])"

# 单测覆盖（MockTransport，不依赖外网）
.venv/bin/python -m pytest tests/test_research_profile.py -q
```

| 现象 | 原因 | 解决 |
|---|---|---|
| 研究任务证据为空 | `search_provider=local` 但没有 `web_snapshot` 空间语料 | 导入网页快照，或改用 `duckduckgo`/`auto` |
| 联网很慢或超时 | 网络不可达 / 目标站点慢 | 调小 `AICODING_WEB_FETCH_TIMEOUT`，或改 `local` 离线模式 |
| 抓到的正文为空 | 目标页面是纯 JS 渲染 | 换静态页面，或手动导入正文到 `web_snapshot` 空间 |
| 引用 URL 是 duckduckgo.com | 未解码跳转链接（旧版本） | 确认使用当前版本 `_decode_ddg_url()`；`tests/test_research_profile.py::test_parse_duckduckgo_html_extracts_real_urls` 已覆盖 |
