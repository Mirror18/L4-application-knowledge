"""L4 内部回调路由：供 L3 工作流编排回调执行 Profile 与落定审批结果。

这些端点不是对外业务 API，只由 L3 工作流引擎的 HTTP 工具步骤调用。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app_server.api.deps import get_state
from app_server.core.orchestrator import TaskNotFoundError

router = APIRouter(prefix="/internal/orchestration", tags=["internal"])


class ExecuteCallback(BaseModel):
    """L3 回调：执行某个 L4 任务的 Profile。"""

    task_id: str
    trace_id: str | None = None


class FinalizeCallback(BaseModel):
    """L3 回调：审批落定（approve / reject）。"""

    task_id: str
    decision: str = Field(description="approve 或 reject")
    comment: str | None = None


@router.post("/tasks/execute")
async def execute_task_profile(payload: ExecuteCallback, request: Request) -> Any:
    """执行 Profile 并落库应用数据；异常返回 500 让 L3 将工作流运行置 FAILED。"""
    state = get_state(request)
    parent_span_id = (
        request.headers.get("x-parent-span-id")
        or getattr(request.state, "parent_span_id", None)
    )
    try:
        summary = await state.task_manager.execute_profile(
            payload.task_id, parent_span_id=parent_span_id
        )
    except TaskNotFoundError as exc:
        return JSONResponse(
            status_code=404,
            content={"error": {"message": str(exc), "type": "not_found", "code": "task_not_found"}},
        )
    except Exception as exc:  # noqa: BLE001 - 交给 L3 记录失败原因
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "message": str(exc)[:500],
                    "type": "profile_execution_error",
                    "code": "profile_failed",
                }
            },
        )
    return summary


@router.post("/tasks/finalize")
async def finalize_task_approval(payload: FinalizeCallback, request: Request) -> Any:
    """接收 L3 审批结果回调，更新任务终态与补丁审查状态。"""
    state = get_state(request)
    try:
        task = await state.task_manager.finalize_decision(
            payload.task_id,
            decision=payload.decision,
            comment=payload.comment,
            parent_span_id=request.headers.get("x-parent-span-id"),
        )
    except TaskNotFoundError as exc:
        return JSONResponse(
            status_code=404,
            content={"error": {"message": str(exc), "type": "not_found", "code": "task_not_found"}},
        )
    except ValueError as exc:
        return JSONResponse(
            status_code=400,
            content={"error": {"message": str(exc), "type": "invalid_request_error", "code": "invalid_decision"}},
        )
    return {"task_id": task.id, "status": task.status}


__all__ = ["router"]
