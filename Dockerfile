# syntax=docker/dockerfile:1
# L4 应用与知识层 · FastAPI 服务运行时镜像 (:8400)
# 前端统一由根目录 admin/ 托管 (:8080)

FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOST=0.0.0.0 \
    PORT=8400 \
    AICODING_DATA_DIR=/data \
    AICODING_TRACE_DIR=/traces \
    AICODING_L4_DATABASE_URL=postgresql+asyncpg://aicoding:aicoding@host.docker.internal:55432/aicoding \
    AICODING_L4_DB_SCHEMA=l4 \
    AICODING_RABBITMQ_URL=amqp://aicoding:aicoding@host.docker.internal:5672/

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

# Python 依赖
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 应用代码
COPY app_server ./app_server
COPY pyproject.toml README.md ./

# 数据与 Trace 目录
RUN mkdir -p /data /traces

EXPOSE 8400

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8400/healthz || exit 1

CMD ["python", "-m", "app_server"]
