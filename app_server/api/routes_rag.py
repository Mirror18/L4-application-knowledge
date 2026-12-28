"""RAG 专有路由：跨空间问答（同步/异步）与会话线程。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app_server.api.deps import get_state
from app_server.api.errors import bad_request, not_found
from app_server.core.models.task import TaskCreate
from app_server.core.orchestrator import TaskNotFoundError

router = APIRouter(prefix="/v1/apps/rag", tags=["rag"])


class RagQueryRequest(BaseModel):
    """跨空间问答请求体。"""

    query: str = Field(description="用户问题")
    space_ids: list[str] = Field(default_factory=list, description="目标空间列表（空则自动路由）")
    top_k: int | None = None
    tenant_id: str | None = None
    thread_id: str | None = Field(default=None, description="可选会话线程 ID（多轮）")
    async_mode: bool = False


@router.post("/query")
async def rag_query(payload: RagQueryRequest, request: Request) -> Any:
    """针对指定空间列表发起跨空间问答（带引用与校验结果）。"""
    state = get_state(request)
    if not payload.query.strip():
        return bad_request("query 不能为空")
    space_ids = list(payload.space_ids)
    if payload.thread_id:
        async with state.database.session() as session:
            from app_server.core.store import Repositories

            thread = await Repositories(session).tasks.get_thread(payload.thread_id)
        if thread is None:
            return not_found(f"会话不存在: {payload.thread_id}", code="thread_not_found")
        if not space_ids:
            async with state.database.session() as session:
                from app_server.core.store import Repositories

                space_ids = await Repositories(session).tasks.thread_space_ids(payload.thread_id)
    input_params: dict[str, Any] = {
        "query": payload.query,
        "space_ids": space_ids,
    }
    if payload.top_k is not None:
        input_params["top_k"] = payload.top_k
    if payload.tenant_id:
        input_params["tenant_id"] = payload.tenant_id
    if payload.thread_id:
        input_params["thread_id"] = payload.thread_id
    trace_id = request.state.trace_id

    task_create = TaskCreate(
        app_type="rag",
        title=f"RAG: {payload.query[:40]}",
        input_params=input_params,
        trace_id=trace_id,
    )
    if payload.async_mode:
        task = await state.task_manager.create_task(task_create, trace_id=trace_id)
        import asyncio

        asyncio.create_task(state.task_manager.run_task(task.id))
        return {"id": task.id, "task_id": task.id, "status": task.status, "trace_id": task.trace_id}

    final = await state.task_manager.submit_and_run(task_create, trace_id=trace_id)
    return {
        "task_id": final.id,
        "status": final.status,
        "answer": final.output_result,
        "citations": [c.model_dump(mode="json") for c in final.citations],
        "usage": {
            "input_tokens": final.input_tokens,
            "output_tokens": final.output_tokens,
            "total_tokens": final.total_tokens,
            "cost_usd": final.total_cost_usd,
            "latency_ms": final.latency_ms,
        },
        "trace_id": final.trace_id,
    }


class ThreadCreate(BaseModel):
    """创建会话线程请求体。"""

    title: str = "新会话"
    selected_space_ids: list[str] = Field(default_factory=list)


@router.post("/threads")
async def create_thread(payload: ThreadCreate, request: Request) -> Any:
    """创建一个 RAG 会话线程。"""
    state = get_state(request)
    async with state.database.session() as session:
        from app_server.core.store import Repositories

        repos = Repositories(session)
        row = await repos.tasks.create_thread(
            title=payload.title, selected_space_ids=payload.selected_space_ids
        )
        return {
            "id": row.id,
            "title": row.title,
            "selected_space_ids": await repos.tasks.thread_space_ids(row.id),
            "created_at": row.created_at.isoformat(),
        }


@router.get("/threads")
async def list_threads(request: Request) -> Any:
    """列出全部会话线程。"""
    state = get_state(request)
    async with state.database.session() as session:
        from app_server.core.store import Repositories

        repos = Repositories(session)
        rows = await repos.tasks.list_threads()
        threads = [
            {
                "id": row.id,
                "title": row.title,
                "selected_space_ids": await repos.tasks.thread_space_ids(row.id),
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]
    return {"threads": threads}


@router.get("/threads/{thread_id}/messages")
async def list_thread_messages(thread_id: str, request: Request) -> Any:
    """列出会话线程的历史消息。"""
    state = get_state(request)
    async with state.database.session() as session:
        from app_server.core.store import Repositories

        repos = Repositories(session)
        thread = await repos.tasks.get_thread(thread_id)
        if thread is None:
            return not_found(f"会话不存在: {thread_id}", code="thread_not_found")
        messages = await repos.tasks.list_messages(thread_id)
    return {
        "thread_id": thread_id,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "tokens_used": m.tokens_used,
                "cost_usd": float(m.cost_usd or 0),
                "trace_id": m.trace_id,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
    }
