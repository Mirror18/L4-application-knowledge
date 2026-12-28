"""Research 专有路由：研究报告任务与导出。"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app_server.api.deps import get_state
from app_server.api.errors import bad_request, not_found
from app_server.core.models.task import TaskCreate
from app_server.core.orchestrator import TaskNotFoundError

router = APIRouter(prefix="/v1/apps/research", tags=["research"])


class ResearchRequest(BaseModel):
    """发起研究任务请求体。"""

    topic: str = Field(description="研究主题")
    max_subquestions: int = 4
    top_k: int = 3
    space_ids: list[str] = Field(default_factory=list)
    snapshot_space_id: str | None = None
    fetch_pages: bool = True
    async_mode: bool = False


@router.post("/tasks")
async def create_research_task(payload: ResearchRequest, request: Request) -> Any:
    """发起 Deep Research 任务（子问题树 → 抓取 → 交叉验证 → 长报告）。"""
    state = get_state(request)
    if not payload.topic.strip():
        return bad_request("topic 不能为空")
    input_params: dict[str, Any] = {
        "topic": payload.topic,
        "max_subquestions": payload.max_subquestions,
        "top_k": payload.top_k,
        "space_ids": payload.space_ids,
        "fetch_pages": payload.fetch_pages,
    }
    if payload.snapshot_space_id:
        input_params["snapshot_space_id"] = payload.snapshot_space_id
    trace_id = request.state.trace_id
    task_create = TaskCreate(
        app_type="research",
        title=f"Research: {payload.topic[:40]}",
        input_params=input_params,
        trace_id=trace_id,
    )
    if payload.async_mode:
        task = await state.task_manager.create_task(task_create, trace_id=trace_id)
        asyncio.create_task(state.task_manager.run_task(task.id))
        return {"id": task.id, "task_id": task.id, "status": task.status, "trace_id": task.trace_id}
    final = await state.task_manager.submit_and_run(task_create, trace_id=trace_id)
    return final.model_dump(mode="json")


@router.get("/tasks/{task_id}/report")
async def export_report(task_id: str, request: Request) -> Any:
    """以 Markdown 文本导出研究报告。"""
    state = get_state(request)
    try:
        task = await state.task_manager.get_task(task_id)
    except TaskNotFoundError as exc:
        return not_found(str(exc), code="task_not_found")
    if task.app_type != "research":
        return bad_request("该任务不是 research 类型", code="invalid_app_type")
    object_key = None
    try:
        import sys
        from pathlib import Path as _Path
        _root = str(_Path(__file__).resolve().parents[3])
        if _root not in sys.path: sys.path.insert(0, _root)
        from platform_bridge.storage_client import enabled as storage_enabled, store_bytes
        if storage_enabled():
            object_key = store_bytes(f"{getattr(task, 'tenant_id', 'default') or 'default'}/{task_id}/research/report.md",
                        (task.output_result or "").encode("utf-8"), "text/markdown",
                        tenant=getattr(task, 'tenant_id', 'default') or 'default',
                        trace_id=getattr(task, 'trace_id', None))
    except Exception as exc:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).warning(
            "event=degrade component=storage reason=upload_failed fallback=local trace_id=%s error=%s",
            task.trace_id, exc)
    return PlainTextResponse(
        task.output_result or "",
        media_type="text/markdown; charset=utf-8",
        headers={"X-Trace-Id": task.trace_id, **({"X-Storage-Key": object_key} if object_key else {})},
    )
