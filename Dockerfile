# syntax=docker/dockerfile:1
# L4 应用与知识层 · 多阶段构建
#   stage 1 (web-builder): Node 20 构建 Vue 3 工作台
#   stage 2 (runtime):     Python 3.12 运行 FastAPI (:8400) + Nginx 托管前端 (:8080)
#
# 说明：最终镜像同时包含 Nginx 与 Uvicorn（由 supervisord 管理），
# 因此单容器即可提供 8400(API) + 8080(Web) 两个端口，便于腾讯云单机部署。

# ---------------------------------------------------------------- web 构建
FROM node:20-alpine AS web-builder
WORKDIR /build/web
COPY web/package*.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

# ---------------------------------------------------------------- 运行镜像
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0 \
    PORT=8400 \
    WEB_PORT=8080 \
    AICODING_DATA_DIR=/data \
    AICODING_TRACE_DIR=/traces \
    AICODING_L4_DATABASE_URL=postgresql+asyncpg://aicoding:aicoding@host.docker.internal:55432/aicoding \
    AICODING_L4_DB_SCHEMA=l4 \
    AICODING_RABBITMQ_URL=amqp://aicoding:aicoding@host.docker.internal:5672/

WORKDIR /app

# 系统依赖：nginx（静态前端 + 反向代理）、supervisor（进程管理）、curl（健康检查）
RUN apt-get update \
    && apt-get install -y --no-install-recommends nginx supervisor curl \
    && rm -rf /var/lib/apt/lists/*

# Python 依赖
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 应用代码
COPY app_server ./app_server
COPY pyproject.toml README.md ./

# 前端构建产物
COPY --from=web-builder /build/web/dist /usr/share/nginx/html

# Nginx 与 Supervisor 配置
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY deploy/nginx-main.conf /etc/nginx/nginx.conf
COPY deploy/supervisord.conf /etc/supervisor/conf.d/l4.conf

# 数据与 Trace 目录（可挂载卷）
RUN mkdir -p /data /traces

EXPOSE 8400 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8400/healthz || exit 1

CMD ["supervisord", "-c", "/etc/supervisor/conf.d/l4.conf", "-n"]
