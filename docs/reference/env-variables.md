# 环境变量字典（Reference）

> 所有配置通过环境变量注入；`app_server/config.py::load_settings()` 每次调用重新读取，
> 未设置的变量回退到下表默认值。容器部署时由 `docker-compose.yml` 或 `docker run -e` 注入。

---

## 1. 服务与存储

| 变量 | 默认值 | 说明 |
|---|---|---|
| `HOST` | `0.0.0.0` | API 监听地址 |
| `PORT` | `8400` | API 监听端口（契约端口） |
| `WEB_PORT` | `8080` | 前端端口（仅文档/容器配置引用） |
| `AICODING_L4_DATABASE_URL`（兼容 `DATABASE_URL`） | `postgresql+asyncpg://aicoding:aicoding@127.0.0.1:55432/aicoding` | PostgreSQL URL（Flyway schema `l4`） |
| `AICODING_L4_DB_SCHEMA` | `l4` | 本层 schema |
| `AICODING_RABBITMQ_URL` | 空 | RabbitMQ 事件总线（跨节点 SSE 广播） |
| `AICODING_DATA_DIR` | `./data` | 运行态数据目录（自动创建） |
| `AICODING_TRACE_DIR` | `./traces` | Trace JSONL 输出目录（自动创建，文件 `trace.jsonl`） |

---

## 2. 下层服务契约

| 变量 | 默认值 | 说明 |
|---|---|---|
| `AICODING_GATEWAY_URL` | `http://127.0.0.1:8100/v1` | L1 模型网关（OpenAI 兼容，尾部 `/` 自动去除） |
| `AICODING_GATEWAY_KEY` | `default_key` | L1 鉴权 Bearer Key |
| `AICODING_AGENT_URL` | `http://127.0.0.1:8200` | L2 Agent 运行时 |
| `AICODING_WORKFLOW_URL` | `http://127.0.0.1:8300` | L3 工作流编排 |
| `AICODING_DEFAULT_MODEL` | `qwen3-0.6b` | 默认模型名 |

---

## 3. 运行模式

| 变量 | 默认值 | 可选值 | 说明 |
|---|---|---|---|
| `AICODING_LLM_MODE` | `l1` | `l1` / `mock` | `l1` 调用真实 L1 网关；`mock` 使用内置 `MockLLMClient`（离线演示/测试） |
| `AICODING_SANDBOX_MODE` | `l2` | 仅 `l2` | 统一委托 L2 Agent 运行时（`test_runner` MCP 工具）执行测试沙箱 |
| `AICODING_L4_CALLBACK_URL` | `http://127.0.0.1:8400` | http(s) URL | L3 编排回调 L4 内部执行/审批落定端点的地址（容器/异机部署时需设为 L3 可达地址） |
| `AICODING_SEARCH_PROVIDER` | `auto` | `auto` / `local` / `duckduckgo` | Research 搜索提供者：`auto` 先联网后本地快照 |

---

## 4. 调用行为

| 变量 | 默认值 | 说明 |
|---|---|---|
| `AICODING_REQUEST_TIMEOUT` | `120.0` | 调用下层的 HTTP 超时（秒） |
| `AICODING_MAX_RETRIES` | `3` | 仅对幂等请求（GET/HEAD/OPTIONS）在网络错误 / 429 / 5xx 时指数退避重试；对话、建任务、审批等 POST 不自动重试，避免重复计费或重复任务 |
| `AICODING_RETRY_BACKOFF` | `0.2` | 首次退避秒数（每次 ×2，上限 5s） |
| `AICODING_WEB_FETCH_TIMEOUT` | `15.0` | 网页抓取超时（秒） |
| `AICODING_WEB_FETCH_MAX_BYTES` | `2000000` | 网页响应最大字节数 |
| `AICODING_WEB_FETCH_MAX_CHARS` | `20000` | 网页正文提取最大字符数 |

---

## 5. 检索与切片

| 变量 | 默认值 | 说明 |
|---|---|---|
| `AICODING_CHUNK_SIZE` | `800` | 切片目标字符数（空间 `config.chunk_size` 可覆盖） |
| `AICODING_CHUNK_OVERLAP` | `100` | 相邻切片重叠字符数 |
| `AICODING_EMBEDDING_DIM` | `256` | 本地哈希向量维度 |
| `AICODING_RETRIEVAL_TOP_K` | `6` | 混合检索返回切片数 |
| `AICODING_BM25_K1` | `1.5` | BM25 词频饱和参数 |
| `AICODING_BM25_B` | `0.75` | BM25 长度归一化参数 |

---

## 6. 计费折算

| 变量 | 默认值 | 说明 |
|---|---|---|
| `AICODING_PRICE_INPUT_PER_1M_USD` | `0.0` | 输入 Token 单价（USD / 1M tokens），用于本地成本估算 |
| `AICODING_PRICE_OUTPUT_PER_1M_USD` | `0.0` | 输出 Token 单价（USD / 1M tokens） |
| `AICODING_USD_TO_RMB_RATE` | `7.2` | 美元兑人民币汇率（前端成本看板折算 ¥） |

> 真实计费以 L1 网关 `/admin/usage`、`/admin/costs` 为准；L4 优先使用 L1 非流式响应头 `X-Cost-Usd`，仅在网关未回传时按本地单价做兜底折算。

---

## 7. 前端（构建/开发期）

| 变量 | 默认值 | 说明 |
|---|---|---|
| `VITE_API_BASE` | 空串（同源） | 前端请求 API 的前缀；同源部署无需设置 |
| `VITE_API_TARGET` | `http://127.0.0.1:8400` | Vite dev server 代理 `/v1`、`/healthz` 的目标 |

---

## 8. 容器部署示例

```yaml
environment:
  AICODING_GATEWAY_URL: http://host.docker.internal:8100/v1
  AICODING_GATEWAY_KEY: sk-your-key
  AICODING_AGENT_URL: http://host.docker.internal:8200
  AICODING_WORKFLOW_URL: http://host.docker.internal:8300
  AICODING_LLM_MODE: mock          # 离线演示
  AICODING_SEARCH_PROVIDER: local
  AICODING_L4_DATABASE_URL: postgresql+asyncpg://aicoding:aicoding@host.docker.internal:55432/aicoding
  AICODING_DATA_DIR: /data
  AICODING_TRACE_DIR: /traces
```
