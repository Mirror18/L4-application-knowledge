# 腾讯云一键部署指南（Docker + Nginx 同源）

> 目标：把 L4 应用与知识层（API :8400 + Web :8080）部署到腾讯云 CVM，公网可访问，
> 复用 L1/L2/L3（或先用 Mock 模式离线演示）。

---

## 1. 前置条件

- 一台腾讯云 CVM（推荐 Ubuntu 22.04 / 2C4G 起，镜像已装 Docker）
- 安全组入站放行：`22`（SSH）、`8080`（Web 工作台）、`8400`（REST API，可选）
- 若接入真实 L1/L2/L3：它们与本服务在同一 VPC 内可达（默认端口 8100 / 8200 / 8300）

---

## 2. 获取代码

```bash
git clone <your-repo> aicoding
cd aicoding/L4-application-knowledge
```

---

## 3. 配置环境变量

在项目根目录创建 `.env`（不要提交到 git）：

```bash
# ---- 下层服务（若暂时没有 L1/L2/L3，把 LLM_MODE 设为 mock 即可离线演示）
AICODING_LLM_MODE=mock                 # mock（离线演示）| l1（接真实模型网关）
AICODING_SEARCH_PROVIDER=local         # auto（先 DuckDuckGo 后本地）| local | duckduckgo
AICODING_GATEWAY_URL=http://10.0.0.10:8100/v1
AICODING_GATEWAY_KEY=sk-your-key
AICODING_AGENT_URL=http://10.0.0.10:8200
AICODING_WORKFLOW_URL=http://10.0.0.10:8300
AICODING_DEFAULT_MODEL=qwen3-0.6b
```

> `docker-compose.yml` 中默认把 L1/L2/L3 指向 `host.docker.internal:8100/8200/8300`
> （容器内通过 `host-gateway` 访问宿主机），同机部署时无需修改。

---

## 4. 一键构建与启动

```bash
docker compose up -d --build
```

若服务器未安装 compose 插件：

```bash
# 方式一：安装 compose 插件（推荐）
sudo apt-get install -y docker-compose-plugin

# 方式二：直接用 docker 命令
docker build -t aicoding-l4:0.1.0 .
docker run -d --name aicoding-l4 \
  --env-file .env \
  -p 8400:8400 -p 8080:8080 \
  -v l4_data:/data -v l4_traces:/traces \
  --add-host host.docker.internal:host-gateway \
  --restart unless-stopped \
  aicoding-l4:0.1.0
```

---

## 5. 验收检查

```bash
# 1) API 健康检查
curl http://localhost:8400/healthz
# => {"status":"ok"}

# 2) Web 工作台（Nginx 静态页）
curl -o /dev/null -w "%{http_code}\n" http://localhost:8080/
# => 200

# 3) 同源反向代理：Web 端口访问 API
curl http://localhost:8080/v1/system/info

# 4) 容器健康状态
docker ps --filter name=aicoding-l4
# STATUS 应显示 (healthy)

# 5) 下层可达性探测
curl http://localhost:8400/v1/system/downstream
```

浏览器打开 `http://<CVM 公网 IP>:8080` 即可使用统一工作台。

---

## 6. 单容器架构说明

最终镜像由 `supervisord` 托管两个进程：

| 进程 | 端口 | 说明 |
|---|---|---|
| `uvicorn app_server.api.app:app` | 8400 | FastAPI REST + SSE |
| `nginx` | 8080 | 托管 `dist/` 静态前端 + 反向代理 `/v1/` 到 127.0.0.1:8400 |

- 前端与 API **同源**（都从 8080 访问），因此不需要 `VITE_API_BASE`、也不需要处理跨域；
- Nginx 对 `/v1/` 关闭 `proxy_buffering`、`proxy_read_timeout 3600s`，保证 SSE 长连接不被缓冲或切断；
- 数据卷：`l4_data → /data`（本地结果/降解兜底）、`l4_traces → /traces`（Trace JSONL）；结构化数据走共享 PostgreSQL `l4` schema。

---

## 7. 常见问题

| 现象 | 原因 | 解决 |
|---|---|---|
| 页面 502 / 接口超时 | Nginx 代理缓冲了 SSE | 确认 `deploy/nginx.conf` 里 `proxy_buffering off;`（镜像已内置） |
| 任务失败 `GatewayUnavailableError` | `AICODING_LLM_MODE=l1` 但 L1 不可达 | 先用 `AICODING_LLM_MODE=mock` 验证链路，再排查 L1 地址与 Key |
| 容器内连不到宿主机 L1 | 缺少 host-gateway | `docker run` 加 `--add-host host.docker.internal:host-gateway`（compose 已内置） |
| 数据丢失 | 未挂载卷 | 确认 `-v l4_data:/data` |
| 中文乱码 | 终端/编码 | 接口统一 UTF-8 JSON，无需额外设置 |

---

## 8. 安全建议

- 8400 可只绑定内网（`-p 127.0.0.1:8400:8400`），仅通过 8080 的 Nginx 反代暴露；
- 生产接入真实模型时，`AICODING_GATEWAY_KEY` 通过 `.env` 或密钥管理注入，绝不入库；
- 需要 HTTPS 时，在 CVM 前置一层 Nginx / CLB 终止 TLS 并转发到 8080。
