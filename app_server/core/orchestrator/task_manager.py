"""任务管理门面：L4 应用数据 + Profile 执行；生命周期/状态机/审批委托 L3。

职责边界：
- L4（本模块）：任务记录、Profile 执行（Runtime：步骤/证据/引用/补丁/SSE）、
  应用数据落库与前端事件广播；
- L3：任务状态机、持久化编排、重试、审批挂起与恢复（通过 `TaskOrchestrator` 调用）。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from app_server.clients import ServiceClients
from app_server.config import Settings
from app_server.core.evidence import EvidenceCollector
from app_server.core.models.ids import new_span_id
from app_server.core.models.task import TaskCreate, TaskRead, TaskStepEvent
from app_server.core.orchestrator.event_stream import EventStream
from app_server.core.orchestrator.local_orchestrator import LocalTaskOrchestrator
from app_server.core.orchestrator.orchestrator import L3TaskOrchestrator
from app_server.core.orchestrator.port import (
    TaskOrchestrator,
    WORKFLOW_APPROVAL,
    WORKFLOW_DIRECT,
)
from app_server.core.orchestrator.runtime import Runtime
from app_server.core.orchestrator.state import (
    InvalidTransitionError,
    TaskContext,
    utcnow,
)
from app_server.core.store.db import Database
from app_server.core.store.repository import Repositories
from app_server.trace import Tracer, new_trace_id, tracer as global_tracer


@dataclass
class ProfileResult:
    """Profile 执行产出。"""

    output_result: str
    citations: list[dict[str, Any]] = field(default_factory=list)
    extras: dict[str, Any] = field(default_factory=dict)
    verification: dict[str, Any] | None = None


class AppProfile(Protocol):
    """三大应用 Profile 的统一接口。"""

    name: str

    async def run(self, runtime: Runtime) -> ProfileResult: ...


class TaskNotFoundError(LookupError):
    """任务不存在。"""


class TaskManager:
    """任务编排门面（被 API 层调用）。"""

    def __init__(
        self,
        *,
        database: Database,
        settings: Settings,
        clients: ServiceClients,
        stream: EventStream | None = None,
        tracer: Tracer | None = None,
        orchestrator: TaskOrchestrator | None = None,
    ) -> None:
        self.database = database
        self.settings = settings
        self.clients = clients
        self.stream = stream or EventStream()
        self.tracer = tracer or global_tracer
        self.orchestrator: TaskOrchestrator = (
            orchestrator
            or (
                LocalTaskOrchestrator()
                if settings.orchestrator_mode == "local"
                else L3TaskOrchestrator(settings, clients.l3)
            )
        )
        bind = getattr(self.orchestrator, "bind", None)
        if callable(bind):
            bind(self)
        self._profiles: dict[str, AppProfile] = {}

    # ------------------------------------------------------------------ Profile 注册

    def register_profile(self, app_type: str, profile: AppProfile) -> None:
        self._profiles[app_type] = profile

    def get_profile(self, app_type: str) -> AppProfile:
        if app_type not in self._profiles:
            raise KeyError(f"未注册的应用 Profile: {app_type}")
        return self._profiles[app_type]

    # ------------------------------------------------------------------ 创建

    async def create_task(
        self,
        payload: TaskCreate,
        *,
        trace_id: str | None = None,
    ) -> TaskRead:
        """创建任务记录（状态 pending）。"""
        resolved_trace = trace_id or payload.trace_id or new_trace_id()
        async with self.database.session() as session:
            repos = Repositories(session)
            task = await repos.tasks.create(payload, trace_id=resolved_trace)
        self.stream.publish(
            task.id,
            "task",
            {"status": "pending", "app_type": task.app_type, "title": task.title},
        )
        self.tracer.record_event(
            trace_id=resolved_trace,
            name="task_created",
            kind="app_task",
            span_id=task.span_id,
            attrs={"task_id": task.id, "app_type": task.app_type},
        )
        return task

    # ------------------------------------------------------------------ Profile 执行（L3 回调）

    async def execute_profile(
        self, task_id: str, *, parent_span_id: str | None = None
    ) -> dict[str, Any]:
        """执行任务对应的 Profile 并落库应用数据（不改变任务状态，由 L3 编排决定终态）。"""
        task = await self.get_task(task_id)
        started = time.perf_counter()
        context = TaskContext(
            task_id=task_id,
            app_type=task.app_type,
            title=task.title,
            trace_id=task.trace_id,
            input_params=dict(task.input_params or {}),
            status="running",
            span_id=new_span_id(),
            parent_span_id=parent_span_id,
            evidence=EvidenceCollector(database=self.database),
        )
        runtime = Runtime(
            context=context,
            database=self.database,
            settings=self.settings,
            clients=self.clients,
            stream=self.stream,
            tracer=self.tracer,
        )
        self.tracer.record_event(
            trace_id=task.trace_id,
            name="profile_started",
            kind="app_task",
            span_id=context.span_id,
            parent_id=parent_span_id,
            attrs={"task_id": task_id, "app_type": task.app_type},
        )
        try:
            profile = self.get_profile(task.app_type)
            result = await profile.run(runtime)
        except Exception as exc:  # noqa: BLE001 - 失败信息持久化后交给 L3 判定 FAILED
            latency_ms = int((time.perf_counter() - started) * 1000)
            await self._persist_profile_failure(task_id, context, str(exc), latency_ms)
            raise
        latency_ms = int((time.perf_counter() - started) * 1000)
        await self._persist_profile_result(task_id, context, result, latency_ms)
        return {
            "task_id": task_id,
            "requires_approval": context.status == "waiting_approval",
            "output_chars": len(result.output_result or ""),
        }

    async def _persist_profile_result(
        self,
        task_id: str,
        context: TaskContext,
        result: ProfileResult,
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
        async with self.database.session() as session:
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

    async def _persist_profile_failure(
        self,
        task_id: str,
        context: TaskContext,
        error_message: str,
        latency_ms: int,
    ) -> None:
        try:
            await context.evidence.persist()
        except Exception:  # pragma: no cover - 失败路径尽力而为
            pass
        async with self.database.session() as session:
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

    # ------------------------------------------------------------------ 执行（状态机在 L3）

    def _workflow_id_for(self, task: TaskRead) -> str:
        params = task.input_params or {}
        approval = task.app_type == "coding" and bool(params.get("require_approval", True))
        return WORKFLOW_APPROVAL if approval else WORKFLOW_DIRECT

    async def run_task(self, task_id: str) -> TaskRead:
        """把任务交给 L3 工作流编排执行，并把 L3 状态映射回 L4 任务记录。"""
        task = await self.get_task(task_id)
        if task.status in {"completed", "cancelled"}:
            raise InvalidTransitionError(
                f"任务状态不允许从 {task.status} 迁移到 running"
            )
        await self._set_status(task_id, "running")
        self.stream.publish(task_id, "task", {"status": "running"})
        self.tracer.record_event(
            trace_id=task.trace_id,
            name="task_started",
            kind="app_task",
            span_id=new_span_id(),
            parent_id=task.span_id,
            attrs={"task_id": task_id, "app_type": task.app_type},
        )
        workflow_id = self._workflow_id_for(task)
        try:
            outcome = await self.orchestrator.start(
                task, workflow_id=workflow_id, trace_id=task.trace_id
            )
        except Exception as exc:  # noqa: BLE001 - 编排不可用统一收敛为 failed
            return await self._mark_failed(task_id, task, str(exc), final_status="failed")
        if outcome.run_id:
            await self._set_status(task_id, "running", l3_run_id=outcome.run_id)
        status = (outcome.status or "").upper()
        if status == "COMPLETED":
            return await self._mark_completed(task_id, task)
        if status == "SUSPENDED":
            await self._set_status(task_id, "waiting_approval")
            self.stream.publish(task_id, "task", {"status": "waiting_approval"})
            self.tracer.record_event(
                trace_id=task.trace_id,
                name="task_waiting_approval",
                kind="approval",
                span_id=new_span_id(),
                parent_id=task.span_id,
                attrs={"task_id": task_id, "app_type": task.app_type},
            )
            return await self.get_task(task_id)
        final_status = "cancelled" if status == "CANCELLED" else "failed"
        return await self._mark_failed(
            task_id, task, outcome.error or f"L3 编排返回状态: {status or 'UNKNOWN'}",
            final_status=final_status,
        )

    async def _mark_completed(self, task_id: str, task: TaskRead) -> TaskRead:
        current = await self.get_task(task_id)
        if current.status != "completed":
            await self._set_status(task_id, "completed", completed_at=utcnow())
        final = await self.get_task(task_id)
        self.stream.close(
            task_id,
            event="done",
            data={
                "status": "completed",
                "latency_ms": final.latency_ms,
                "total_tokens": final.total_tokens,
                "input_tokens": final.input_tokens,
                "output_tokens": final.output_tokens,
                "total_cost_usd": final.total_cost_usd,
                "citation_count": len(final.citations),
            },
        )
        self.tracer.record_event(
            trace_id=task.trace_id,
            name="task_completed",
            kind="app_task",
            span_id=new_span_id(),
            parent_id=task.span_id,
            latency_ms=final.latency_ms,
            input_tokens=final.input_tokens,
            output_tokens=final.output_tokens,
            cost_usd=final.total_cost_usd,
            attrs={"task_id": task_id, "citations": len(final.citations)},
        )
        return final

    async def _mark_failed(
        self,
        task_id: str,
        task: TaskRead,
        error: str,
        *,
        final_status: str = "failed",
    ) -> TaskRead:
        current = await self.get_task(task_id)
        fields: dict[str, Any] = {"completed_at": utcnow()}
        if final_status == "failed":
            fields["error_message"] = current.error_message or error
        await self._set_status(task_id, final_status, **fields)
        final = await self.get_task(task_id)
        message = final.error_message or error
        self.stream.close(
            task_id,
            event="done",
            data={
                "status": final_status,
                "error_message": message,
                "latency_ms": final.latency_ms,
                "total_tokens": final.total_tokens,
                "total_cost_usd": final.total_cost_usd,
            },
        )
        self.tracer.record_event(
            trace_id=task.trace_id,
            name="task_cancelled" if final_status == "cancelled" else "task_failed",
            kind="app_task",
            span_id=new_span_id(),
            parent_id=task.span_id,
            latency_ms=final.latency_ms,
            status="error" if final_status == "failed" else "ok",
            error=message if final_status == "failed" else None,
            attrs={"task_id": task_id},
        )
        return final

    # ------------------------------------------------------------------ 审批（语义在 L3）

    async def resolve_approval(
        self,
        task_id: str,
        *,
        decision: str,
        comment: str | None = None,
        patch_ids: list[str] | None = None,
    ) -> TaskRead:
        """人工审批：委托 L3 唤醒审批步骤，由 L3 回调 finalize 落库。"""
        if decision not in {"approve", "reject"}:
            raise ValueError("decision 必须是 approve 或 reject")
        task = await self.get_task(task_id)
        if task.status != "waiting_approval":
            raise InvalidTransitionError(
                f"任务 {task_id} 当前状态为 {task.status}，无法提交审批"
            )
        await self.orchestrator.approve(task, decision=decision, comment=comment)
        return await self.get_task(task_id)

    async def finalize_decision(
        self,
        task_id: str,
        *,
        decision: str,
        comment: str | None = None,
        patch_ids: list[str] | None = None,
        parent_span_id: str | None = None,
    ) -> TaskRead:
        """L3 审批完成回调：更新补丁审批状态、任务终态并广播事件。"""
        if decision not in {"approve", "reject"}:
            raise ValueError("decision 必须是 approve 或 reject")
        task = await self.get_task(task_id)
        review_status = "approved" if decision == "approve" else "rejected"
        final_status = "completed" if decision == "approve" else "cancelled"
        async with self.database.session() as session:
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
        self.stream.publish(
            task_id,
            "approval_result",
            {"decision": decision, "review_status": review_status, "status": final_status},
        )
        self.stream.close(
            task_id,
            event="done",
            data={"status": final_status, "decision": decision},
        )
        self.tracer.record_event(
            trace_id=task.trace_id,
            name="coding_patch_reviewed",
            kind="approval",
            span_id=new_span_id(),
            parent_id=parent_span_id or task.span_id,
            status="ok" if decision == "approve" else "error",
            attrs={
                "task_id": task_id,
                "decision": decision,
                "review_status": review_status,
                "comment": comment,
            },
        )
        return await self.get_task(task_id)

    async def cancel_task(self, task_id: str) -> TaskRead:
        """取消任务：委托 L3 取消运行并同步 L4 记录与事件流。"""
        task = await self.get_task(task_id)
        if task.status in {"completed", "failed", "cancelled"}:
            raise InvalidTransitionError(
                f"任务 {task_id} 已处于终态 {task.status}，无法取消"
            )
        await self.orchestrator.cancel(task)
        await self._set_status(task_id, "cancelled", completed_at=utcnow())
        self.stream.publish(task_id, "task", {"status": "cancelled"})
        self.close_stream(task_id, event="done", data={"status": "cancelled"})
        self.tracer.record_event(
            trace_id=task.trace_id,
            name="task_cancelled",
            kind="app_task",
            span_id=new_span_id(),
            parent_id=task.span_id,
            attrs={"task_id": task_id, "previous_status": task.status},
        )
        return await self.get_task(task_id)

    # ------------------------------------------------------------------ 查询 / 工具

    async def _set_status(self, task_id: str, status: str, **fields: Any) -> None:
        async with self.database.session() as session:
            await Repositories(session).tasks.update(task_id, status=status, **fields)

    async def get_task(self, task_id: str) -> TaskRead:
        async with self.database.session() as session:
            task = await Repositories(session).tasks.get(task_id)
        if task is None:
            raise TaskNotFoundError(f"任务不存在: {task_id}")
        return task

    async def get_task_steps(self, task_id: str) -> list[TaskStepEvent]:
        async with self.database.session() as session:
            return await Repositories(session).tasks.list_steps(task_id)

    async def list_tasks(
        self,
        *,
        app_type: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> list[TaskRead]:
        async with self.database.session() as session:
            return await Repositories(session).tasks.list(
                app_type=app_type, status=status, limit=limit
            )

    async def submit_and_run(
        self,
        payload: TaskCreate,
        *,
        trace_id: str | None = None,
    ) -> TaskRead:
        """创建并同步执行任务（REST 便捷入口）。"""
        task = await self.create_task(payload, trace_id=trace_id)
        return await self.run_task(task.id)

    def close_stream(
        self,
        task_id: str,
        *,
        event: str = "done",
        data: dict[str, Any] | None = None,
    ) -> None:
        self.stream.close(task_id, event=event, data=data)


__all__ = [
    "TaskManager",
    "AppProfile",
    "ProfileResult",
    "TaskNotFoundError",
]
