"""任务路由：提交任务、查询详情、步骤、列表、SSE 事件流、取消。"""

from __future__ import annotations

import asyncio
import json
from typing import Any, AsyncIterator

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app_server.api.deps import get_state
from app_server.api.errors import bad_request, not_found
from app_server.core.models.task import TaskCreate
from app_server.core.orchestrator import TaskNotFoundError
from app_server.core.orchestrator.state import InvalidTransitionError

router = APIRouter(prefix="/v1/tasks", tags=["tasks"])


class TaskSubmit(BaseModel):
    """提交任务请求体（兼容 TaskCreate + 可选异步模式）。"""

    app_type: str = Field(description="research / coding / rag")
    title: str
    input_params: dict[str, Any] = Field(default_factory=dict)
    trace_id: str | None = None
    async_mode: bool = Field(
        default=False, description="true 时立即返回 task_id，后台执行并可用 SSE 跟踪"
    )


def _serialize_task(task: Any) -> dict[str, Any]:
    data = task.model_dump(mode="json")
    return data


@router.post("")
async def submit_task(payload: TaskSubmit, request: Request) -> Any:
    """提交任务。

    - `async_mode=false`（默认）：同步执行完成后返回任务详情（含引用与用量）；
    - `async_mode=true`：立即返回 `task_id`（status=pending），后台执行，
      客户端通过 `/v1/tasks/{id}/events` 跟踪进度。
    """
    state = get_state(request)
    if payload.app_type not in {"research", "coding", "rag"}:
        return bad_request(f"未知的 app_type: {payload.app_type}", code="invalid_app_type")
    trace_id = payload.trace_id or request.headers.get("X-Trace-Id") or request.state.trace_id
    try:
        task_create = TaskCreate(
            app_type=payload.app_type,  # type: ignore[arg-type]
            title=payload.title,
            input_params=payload.input_params,
            trace_id=trace_id,
        )
    except Exception as exc:  # noqa: BLE001
        return bad_request(str(exc))

    if payload.async_mode:
        try:
            task = await state.task_manager.create_task(task_create, trace_id=trace_id)
        except Exception as exc:  # noqa: BLE001
            return bad_request(str(exc))

        async def _runner() -> None:
            try:
                await state.task_manager.run_task(task.id)
            except Exception:  # noqa: BLE001 - 后台任务异常已由 run_task 收敛
                pass

        state.extras.setdefault("background", set()).add(task.id)
        asyncio.create_task(_runner())
        return {
            "id": task.id,
            "task_id": task.id,
            "status": task.status,
            "trace_id": task.trace_id,
        }

    try:
        final = await state.task_manager.submit_and_run(task_create, trace_id=trace_id)
    except InvalidTransitionError as exc:
        return bad_request(str(exc))
    except Exception as exc:  # noqa: BLE001
        return bad_request(str(exc))
    return _serialize_task(final)


@router.get("")
async def list_tasks(
    request: Request,
    app_type: str | None = None,
    status: str | None = None,
    limit: int = 50,
) -> Any:
    """列出任务（可按 app_type / status 过滤）。"""
    state = get_state(request)
    tasks = await state.task_manager.list_tasks(
        app_type=app_type, status=status, limit=min(max(limit, 1), 200)
    )
    return {"tasks": [_serialize_task(t) for t in tasks]}


@router.get("/{task_id}")
async def get_task(task_id: str, request: Request) -> Any:
    """查询任务详情：状态、产出、用量、引用明细。"""
    state = get_state(request)
    try:
        task = await state.task_manager.get_task(task_id)
    except TaskNotFoundError as exc:
        return not_found(str(exc), code="task_not_found")
    return _serialize_task(task)


@router.get("/{task_id}/steps")
async def get_task_steps(task_id: str, request: Request) -> Any:
    """查询任务步骤时序（含子步骤树 parent_step_id）。"""
    state = get_state(request)
    try:
        await state.task_manager.get_task(task_id)
    except TaskNotFoundError as exc:
        return not_found(str(exc), code="task_not_found")
    steps = await state.task_manager.get_task_steps(task_id)
    return {"task_id": task_id, "steps": [s.model_dump(mode="json") for s in steps]}


@router.get("/{task_id}/events")
async def stream_task_events(task_id: str, request: Request) -> Any:
    """SSE 流式事件：任务进度、步骤、证据增量、用量指标、结束事件。"""
    state = get_state(request)
    try:
        await state.task_manager.get_task(task_id)
    except TaskNotFoundError as exc:
        return not_found(str(exc), code="task_not_found")

    stream = state.stream

    async def event_generator() -> AsyncIterator[str]:
        try:
            async for event in stream.subscribe(task_id, replay=True):
                if await request.is_disconnected():
                    break
                yield event.to_sse()
        except asyncio.CancelledError:  # pragma: no cover - 客户端断开
            raise

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "X-Trace-Id": getattr(request.state, "trace_id", ""),
        },
    )


@router.get("/{task_id}/events/history")
async def task_event_history(task_id: str, request: Request) -> Any:
    """查询任务事件历史（用于 SSE 不可用时的轮询回退）。"""
    state = get_state(request)
    return {"task_id": task_id, "events": state.stream.replay(task_id)}


@router.post("/{task_id}/cancel")
async def cancel_task(task_id: str, request: Request) -> Any:
    """取消处于 pending / running / waiting_approval 的任务。"""
    state = get_state(request)
    try:
        task = await state.task_manager.get_task(task_id)
    except TaskNotFoundError as exc:
        return not_found(str(exc), code="task_not_found")
    if task.status in {"completed", "failed", "cancelled"}:
        return bad_request(
            f"任务已处于终态 {task.status}，无法取消", code="invalid_transition"
        )
    try:
        updated = await state.task_manager.cancel_task(task_id)
    except InvalidTransitionError as exc:
        return bad_request(str(exc), code="invalid_transition")
    return {"id": task_id, "status": updated.status}
