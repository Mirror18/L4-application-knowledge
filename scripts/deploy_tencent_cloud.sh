#!/usr/bin/env bash
# L4 应用与知识层 · 腾讯云 CVM 一键部署脚本
#
# 用法：
#   ./scripts/deploy_tencent_cloud.sh                # 构建并启动（默认 mock 离线演示模式）
#   AICODING_LLM_MODE=l1 ./scripts/deploy_tencent_cloud.sh   # 接入真实 L1 网关
#
# 说明：
# - 脚本在目标 CVM 上执行（或通过 ssh 远程执行）；
# - 优先使用 docker compose（插件 / 独立二进制），否则回退 docker run；
# - 完成后打印公网访问地址与健康检查结果。
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

API_PORT="${API_PORT:-8400}"
WEB_PORT="${WEB_PORT:-8080}"
IMAGE="${IMAGE:-aicoding-l4:0.1.0}"
CONTAINER="${CONTAINER:-aicoding-l4}"
LLM_MODE="${AICODING_LLM_MODE:-mock}"
SEARCH_PROVIDER="${AICODING_SEARCH_PROVIDER:-local}"

echo "==> [1/5] 检查 Docker"
if ! command -v docker >/dev/null 2>&1; then
  echo "ERROR: 未找到 docker，请先安装：curl -fsSL https://get.docker.com | sh" >&2
  exit 1
fi
docker info >/dev/null 2>&1 || { echo "ERROR: docker daemon 未运行" >&2; exit 1; }

echo "==> [2/5] 构建镜像 $IMAGE"
docker build -t "$IMAGE" .

echo "==> [3/5] 停止旧容器（若存在）"
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true

echo "==> [4/5] 启动容器（LLM_MODE=$LLM_MODE, SEARCH_PROVIDER=$SEARCH_PROVIDER）"
if docker compose version >/dev/null 2>&1; then
  AICODING_LLM_MODE="$LLM_MODE" AICODING_SEARCH_PROVIDER="$SEARCH_PROVIDER" \
    docker compose up -d --build
else
  docker run -d --name "$CONTAINER" \
    -p "${API_PORT}:8400" -p "${WEB_PORT}:8080" \
    -e AICODING_LLM_MODE="$LLM_MODE" \
    -e AICODING_SEARCH_PROVIDER="$SEARCH_PROVIDER" \
    -e AICODING_GATEWAY_URL="${AICODING_GATEWAY_URL:-http://host.docker.internal:8100/v1}" \
    -e AICODING_GATEWAY_KEY="${AICODING_GATEWAY_KEY:-default_key}" \
    -e AICODING_AGENT_URL="${AICODING_AGENT_URL:-http://host.docker.internal:8200}" \
    -e AICODING_WORKFLOW_URL="${AICODING_WORKFLOW_URL:-http://host.docker.internal:8300}" \
    -e AICODING_DEFAULT_MODEL="${AICODING_DEFAULT_MODEL:-qwen3-0.6b}" \
    -v l4_data:/data -v l4_traces:/traces \
    --add-host host.docker.internal:host-gateway \
    --restart unless-stopped \
    "$IMAGE"
fi

echo "==> [5/5] 等待健康检查"
for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:${API_PORT}/healthz" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done

curl -fsS "http://127.0.0.1:${API_PORT}/healthz" && echo
PUBLIC_IP="$(curl -fsS -m 3 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || echo '<CVM_PUBLIC_IP>')"
echo "API : http://${PUBLIC_IP}:${API_PORT}/healthz"
echo "Web : http://${PUBLIC_IP}:${WEB_PORT}"
echo "部署完成。请确认腾讯云安全组已放行 TCP ${WEB_PORT}（以及可选的 ${API_PORT}）。"
