"""L3 工作流编排客户端：注册/触发/查询/审批（:8300）。"""

from __future__ import annotations


def _unwrap_payload(data):
    """兼容统一包络与旧版原生响应（独立进程/部署场景无需额外 PYTHONPATH）。"""
    if isinstance(data, dict) and {"code", "message", "data", "trace_id"}.issubset(data.keys()):
        return data["data"]
    return data

from typing import Any

from app_server.clients.base import BaseHTTPClient
from app_server.config import Settings


class L3WorkflowClient(BaseHTTPClient):
    """L3 工作流编排引擎（:8300）客户端。"""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: Any = None,
        client: Any = None,
    ) -> None:
        super().__init__(
            settings.workflow_url,
            timeout=settings.request_timeout_seconds,
            max_retries=settings.max_retries,
            backoff_seconds=settings.retry_backoff_seconds,
            transport=transport,
            client=client,
        )
        self.settings = settings

    async def register_workflow(
        self,
        workflow: dict[str, Any] | str,
        *,
        workflow_id: str | None = None,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        if isinstance(workflow, str):
            payload: dict[str, Any] = {"yaml": workflow}
        else:
            payload = dict(workflow)
        if workflow_id:
            payload["id"] = workflow_id
        response = await self.request(
            "POST", "/v1/workflows", json=payload, trace_id=trace_id
        )
        return _unwrap_payload(response.json())

    async def start_run(
        self,
        workflow_id: str,
        *,
        inputs: dict[str, Any] | None = None,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"inputs": inputs or {}}
        if trace_id:
            payload["trace_id"] = trace_id
        response = await self.request(
            "POST",
            f"/v1/workflows/{workflow_id}/runs",
            json=payload,
            trace_id=trace_id,
            parent_span_id=parent_span_id,
            timeout=timeout,
        )
        return _unwrap_payload(response.json())

    async def get_run(self, run_id: str, *, trace_id: str | None = None) -> dict[str, Any]:
        response = await self.request("GET", f"/v1/runs/{run_id}", trace_id=trace_id)
        return _unwrap_payload(response.json())

    async def submit_approval(
        self,
        run_id: str,
        step_id: str,
        *,
        decision: str,
        comment: str | None = None,
        approver: str | None = None,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
        timeout: float | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"decision": decision}
        if comment is not None:
            payload["comment"] = comment
        if approver:
            payload["approver"] = approver
        response = await self.request(
            "POST",
            f"/v1/runs/{run_id}/approvals/{step_id}",
            json=payload,
            trace_id=trace_id,
            parent_span_id=parent_span_id,
            timeout=timeout,
        )
        return _unwrap_payload(response.json())

    async def cancel_run(
        self,
        run_id: str,
        *,
        trace_id: str | None = None,
        parent_span_id: str | None = None,
    ) -> dict[str, Any]:
        response = await self.request(
            "POST",
            f"/v1/runs/{run_id}/cancel",
            trace_id=trace_id,
            parent_span_id=parent_span_id,
        )
        return _unwrap_payload(response.json())

    async def health(self, *, trace_id: str | None = None) -> dict[str, Any]:
        response = await self.request("GET", "/healthz", trace_id=trace_id)
        return _unwrap_payload(response.json())
