"""Coding 专有路由：任务下发、补丁预览与人工审批。"""

from __future__ import annotations

import os as _os, sys as _sys
from pathlib import Path as _Path
_root = str(_Path(__file__).resolve().parents[3])
if _root not in _sys.path: _sys.path.insert(0, _root)
from platform_bridge.audit_client import from_request as _audit_from_request

import asyncio
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app_server.api.deps import get_state
from app_server.api.errors import bad_request, conflict, not_found
from app_server.core.models.diff import DiffReviewAction
from app_server.core.models.task import TaskCreate
from app_server.core.orchestrator import TaskNotFoundError
from app_server.core.orchestrator.state import InvalidTransitionError
from app_server.core.store import Repositories
from app_server.apps.coding.profile import normalize_explicit_path

router = APIRouter(prefix="/v1/apps/coding", tags=["coding"])


class CodingRequest(BaseModel):
    """发起 Coding 任务请求体。"""

    instruction: str = Field(description="修改要求")
    space_ids: list[str] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    workdir: str | None = None
    test_command: list[str] | None = None
    top_k: int = 3
    max_fix_rounds: int = 2
    require_approval: bool = True
    async_mode: bool = False


@router.post("/tasks")
async def create_coding_task(payload: CodingRequest, request: Request) -> Any:
    """发起 Coding Agent 任务（检索 → Diff → 沙箱测试 → 审批挂起）。"""
    state = get_state(request)
    if not payload.instruction.strip():
        return bad_request("instruction 不能为空")
    if not payload.space_ids and not payload.files:
        return bad_request(
            "Coding 任务需要提供 space_ids（代码空间检索）或 files（指定文件）",
            code="missing_files",
        )
    workdir = (payload.workdir or "").strip() or None
    if workdir and not Path(workdir).is_dir():
        return bad_request(f"workdir 不存在或不是目录: {workdir}", code="workdir_not_found")
    try:
        normalized_files = [
            normalize_explicit_path(workdir, str(path)) for path in payload.files
        ]
    except ValueError as exc:
        return bad_request(str(exc), code="invalid_file_path")
    input_params: dict[str, Any] = {
        "instruction": payload.instruction,
        "space_ids": payload.space_ids,
        "files": normalized_files,
        "top_k": payload.top_k,
        "max_fix_rounds": payload.max_fix_rounds,
        "require_approval": payload.require_approval,
    }
    if workdir:
        input_params["workdir"] = workdir
    if payload.test_command:
        input_params["test_command"] = payload.test_command
    trace_id = request.state.trace_id
    task_create = TaskCreate(
        app_type="coding",
        title=f"Coding: {payload.instruction[:40]}",
        input_params=input_params,
        trace_id=trace_id,
    )
    if payload.async_mode:
        task = await state.task_manager.create_task(task_create, trace_id=trace_id)
        asyncio.create_task(state.task_manager.run_task(task.id))
        return {"id": task.id, "task_id": task.id, "status": task.status, "trace_id": task.trace_id}
    final = await state.task_manager.submit_and_run(task_create, trace_id=trace_id)
    _audit_from_request(request, "l4.coding.task.create", resource=final.id)
    return final.model_dump(mode="json")


@router.get("/tasks/{task_id}/patches")
async def list_patches(task_id: str, request: Request) -> Any:
    """列出任务产生的全部代码补丁（含 unified diff 与沙箱结果）。"""
    state = get_state(request)
    try:
        task = await state.task_manager.get_task(task_id)
    except TaskNotFoundError as exc:
        return not_found(str(exc), code="task_not_found")
    async with state.database.session() as session:
        patches = await Repositories(session).tasks.list_patches(task_id)
    patches_key = None
    try:
        import sys
        from pathlib import Path as _Path
        _root = str(_Path(__file__).resolve().parents[3])
        if _root not in sys.path: sys.path.insert(0, _root)
        from platform_bridge.storage_client import enabled as storage_enabled, store_json
        if storage_enabled():
            patches_key = store_json(f"{getattr(task, 'tenant_id', 'default') or 'default'}/{task_id}/coding/patches.json",
                       {"task_id": task_id, "patches": [p.model_dump(mode="json") for p in patches]},
                       tenant=getattr(task, 'tenant_id', 'default') or 'default',
                       trace_id=getattr(task, 'trace_id', None))
    except Exception as exc:  # noqa: BLE001
        import logging
        logging.getLogger(__name__).warning(
            "event=degrade component=storage reason=upload_failed fallback=local trace_id=%s error=%s",
            task.trace_id, exc)
    out = {
        "task_id": task_id,
        "patches": [p.model_dump(mode="json") for p in patches],
    }
    if patches_key:
        out["patches_object_key"] = patches_key
    return out


@router.post("/{task_id}/review")
async def review_task(task_id: str, payload: DiffReviewAction, request: Request) -> Any:
    """人工审批 Coding Agent 生成的 Diff 补丁（approve / reject）。"""
    state = get_state(request)
    try:
        task = await state.task_manager.get_task(task_id)
    except TaskNotFoundError as exc:
        return not_found(str(exc), code="task_not_found")
    if task.app_type != "coding":
        return bad_request("该任务不是 coding 类型", code="invalid_app_type")
    _audit_from_request(request, "l4.coding.review", resource=task_id, detail={"decision": payload.action})
    try:
        updated = await state.task_manager.resolve_approval(
            task_id, decision=payload.action, comment=payload.comment
        )
    except InvalidTransitionError as exc:
        return conflict(str(exc), code="invalid_state")
    except ValueError as exc:
        return bad_request(str(exc))
    return {
        "task_id": task_id,
        "status": updated.status,
        "review_status": "approved" if payload.action == "approve" else "rejected",
        "comment": payload.comment,
    }


@router.get("/tasks/{task_id}/files/{file_path:path}")
async def preview_modified_file(task_id: str, file_path: str, request: Request) -> Any:
    """查看补丁中的修改后内容（用于前端 Diff 视图）。"""
    state = get_state(request)
    async with state.database.session() as session:
        patches = await Repositories(session).tasks.list_patches(task_id)
    target = next((p for p in patches if p.file_path == file_path), None)
    if target is None:
        return not_found(f"补丁中不存在文件: {file_path}", code="patch_file_not_found")
    return {
        "file_path": target.file_path,
        "original": target.original_code_snippet,
        "modified": target.modified_code_snippet,
        "unified_diff": target.unified_diff,
        "sandbox_status": target.sandbox_status,
        "review_status": target.review_status,
    }
