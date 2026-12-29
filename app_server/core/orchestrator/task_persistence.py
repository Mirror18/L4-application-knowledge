"""任务结果持久化助手：把 Profile 产出/失败与审批落库，隔离 SQL 会话细节。"""

from __future__ import annotations

from typing import Any

from app_server.core.orchestrator.state import TaskContext
from app_server.core.store.db import Database
from app_server.core.store.repository import Repositories


async def persist_profile_result(
    database: Database,
    task_id: str,
    context: TaskContext,
    result: Any,
    latency_ms: int,
) -> None:
    """把 Profile 产出（证据/引用/输出/用量）写入 L4 数据库，状态留给 L3 映射。"""
    await context.evidence.persist()
    citations = list(result.citations)
    if not citations and len(context.evidence) > 0:
        citations = [
            {
                "evidence_id": item.id,
                "citation_index": index,
                "claim_text": None,
                "is_verified": True,
            }
            for index, item in sorted(context.evidence.by_index().items())
        ]
    async with database.session() as session:
        repos = Repositories(session)
        if citations:
            await repos.tasks.add_citations(task_id=task_id, citations=citations)
        await repos.tasks.update(
            task_id,
            output_result=result.output_result,
            total_tokens=context.total_tokens,
            input_tokens=context.input_tokens,
            output_tokens=context.output_tokens,
            total_cost_usd=context.total_cost_usd,
            latency_ms=latency_ms,
            degraded=list(context.extras.get("degraded") or []),
        )


async def persist_profile_failure(
    database: Database,
    task_id: str,
    context: TaskContext,
    error_message: str,
    latency_ms: int,
) -> None:
    """记录失败任务的用量/耗时与错误信息（证据尽力落库）。"""
    try:
        await context.evidence.persist()
    except Exception:  # pragma: no cover - 失败路径尽力而为
        pass
    async with database.session() as session:
        repos = Repositories(session)
        await repos.tasks.update(
            task_id,
            total_tokens=context.total_tokens,
            input_tokens=context.input_tokens,
            output_tokens=context.output_tokens,
            total_cost_usd=context.total_cost_usd,
            latency_ms=latency_ms,
            error_message=error_message,
        )


async def apply_approval_updates(
    database: Database,
    task_id: str,
    *,
    review_status: str,
    comment: str | None,
    patch_ids: list[str] | None,
    final_status: str,
) -> None:
    """审批通过/拒绝后更新补丁审查状态与任务终态。"""
    from app_server.core.orchestrator.state import utcnow

    async with database.session() as session:
        repos = Repositories(session)
        patches = await repos.tasks.list_patches(task_id)
        for patch in patches:
            if patch_ids and patch.id not in patch_ids:
                continue
            await repos.tasks.update_patch(
                patch.id,
                review_status=review_status,
                reviewer_comment=comment,
            )
        await repos.tasks.update(
            task_id,
            status=final_status,
            completed_at=utcnow(),
        )
