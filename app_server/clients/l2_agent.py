"""L2 Agent 运行时客户端：`POST /v1/runs`、`GET /v1/runs/{run_id}`、`/healthz`。"""

from __future__ import annotations


def _unwrap_payload(data):
    """兼容统一包络与旧版原生响应（独立进程/部署场景无需额外 PYTHONPATH）。"""
    if isinstance(data, dict) and {"code", "message", "data", "trace_id"}.issubset(data.keys()):
        return data["data"]
    return data

from typing import Any

from app_server.clients.base import BaseHTTPClient
from app_server.config import Settings


class L2AgentClient(BaseHTTPClient):
    """L2 Agent 运行时（:8200）客户端。"""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: Any = None,
        client: Any = None,
    ) -> None:
        super().__init__(
            settings.agent_url,
            timeout=settings.request_timeout_seconds,
            max_retries=settings.max_retries,
            backoff_seconds=settings.retry_backoff_seconds,
            transport=transport,
            client=client,
        )
        self.settings = settings

    async def run_task(
        self,
        task: str,
        *,
        model: str | None = None,
        tools_allow: list[str] | None = None,
        tools_deny: list[str] | None = None,
        max_turns: int | None = None,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"task": task}
        if model:
            payload["model"] = model
        if tools_allow is not None:
            payload["tools_allow"] = tools_allow
        if tools_deny is not None:
            payload["tools_deny"] = tools_deny
        if max_turns is not None:
            payload["max_turns"] = max_turns
        if trace_id:
            payload["trace_id"] = trace_id
        response = await self.request(
            "POST", "/v1/runs", json=payload, trace_id=trace_id,
            parent_span_id=parent_span_id,
        )
        return _unwrap_payload(response.json())

    async def get_run(self, run_id: str, *, trace_id: str | None = None) -> dict[str, Any]:
        response = await self.request(
            "GET", f"/v1/runs/{run_id}", trace_id=trace_id
        )
        return _unwrap_payload(response.json())

    async def health(self, *, trace_id: str | None = None) -> dict[str, Any]:
        response = await self.request("GET", "/healthz", trace_id=trace_id)
        return _unwrap_payload(response.json())
