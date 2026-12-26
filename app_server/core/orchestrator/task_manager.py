"""任务生命周期管理：创建任务、驱动 Profile、汇总引用与终态落库。"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from app_server.clients import ServiceClients
from app_server.config import Settings
from app_server.core.evidence import EvidenceCollector
from app_server.core.models.task import TaskCreate, TaskRead, TaskStepEvent
from app_server.core.orchestrator.event_stream import EventStream
from app_server.core.orchestrator.runtime import Runtime
from app_server.core.orchestrator.state import (
    InvalidTransitionError,
    TaskContext,
    assert_transition,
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
    ) -> None:
        self.database = database
        self.settings = settings
        self.clients = clients
        self.stream = stream or EventStream()
        self.tracer = tracer or global_tracer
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
            attrs={"task_id": task.id, "app_type": task.app_type},
        )
        return task

    # ------------------------------------------------------------------ 执行

    async def run_task(self, task_id: str) -> TaskRead:
        """驱动任务到终态：running → completed / failed。"""
        task = await self.get_task(task_id)
        assert_transition(task.status, "running")
        started = time.perf_counter()
        await self._set_status(task_id, "running")
        self.stream.publish(task_id, "task", {"status": "running"})
        self.tracer.record_event(
            trace_id=task.trace_id,
            name="task_started",
            kind="app_task",
            attrs={"task_id": task_id, "app_type": task.app_type},
        )

        context = TaskContext(
            task_id=task_id,
            app_type=task.app_type,
            title=task.title,
            trace_id=task.trace_id,
            input_params=dict(task.input_params or {}),
            status="running",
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

        try:
            profile = self.get_profile(task.app_type)
            result = await profile.run(runtime)
        except Exception as exc:  # noqa: BLE001 - 任务级失败统一收敛
            latency_ms = int((time.perf_counter() - started) * 1000)
            await self._finalize_failure(task_id, context, str(exc), latency_ms)
            self.stream.close(
                task_id,
                event="done",
                data={
                    "status": "failed",
                    "error_message": str(exc),
                    "latency_ms": latency_ms,
                    "total_tokens": context.total_tokens,
                    "total_cost_usd": context.total_cost_usd,
                },
            )
            self.tracer.record_event(
                trace_id=task.trace_id,
                name="task_failed",
                kind="app_task",
                latency_ms=latency_ms,
                status="error",
                error=str(exc),
                attrs={"task_id": task_id},
            )
            return await self.get_task(task_id)

        latency_ms = int((time.perf_counter() - started) * 1000)
        if context.status == "waiting_approval":
            await self._finalize_waiting_approval(task_id, context, result, latency_ms)
            final = await self.get_task(task_id)
            self.stream.publish(task_id, "task", {"status": "waiting_approval"})
            self.tracer.record_event(
                trace_id=task.trace_id,
                name="task_waiting_approval",
                kind="approval",
                latency_ms=latency_ms,
                attrs={"task_id": task_id, "app_type": task.app_type},
            )
            return final

        await self._finalize_success(task_id, context, result, latency_ms)
        final = await self.get_task(task_id)
        self.stream.close(
            task_id,
            event="done",
            data={
                "status": "completed",
                "latency_ms": latency_ms,
                "total_tokens": context.total_tokens,
                "input_tokens": context.input_tokens,
                "output_tokens": context.output_tokens,
                "total_cost_usd": context.total_cost_usd,
                "citation_count": len(final.citations),
            },
        )
        self.tracer.record_event(
            trace_id=task.trace_id,
            name="task_completed",
            kind="app_task",
            latency_ms=latency_ms,
            input_tokens=context.input_tokens,
            output_tokens=context.output_tokens,
            cost_usd=context.total_cost_usd,
            attrs={"task_id": task_id, "citations": len(final.citations)},
        )
        return final

    async def _set_status(self, task_id: str, status: str, **fields: Any) -> None:
        async with self.database.session() as session:
            await Repositories(session).tasks.update(task_id, status=status, **fields)

    async def _finalize_waiting_approval(
        self,
        task_id: str,
        context: TaskContext,
        result: ProfileResult,
        latency_ms: int,
    ) -> None:
        """任务挂起等待人工审批：写产出与用量，但状态保留 waiting_approval。"""
        await context.evidence.persist()
        citations = list(result.citations)
        async with self.database.session() as session:
            repos = Repositories(session)
            if citations:
                await repos.tasks.add_citations(task_id=task_id, citations=citations)
            await repos.tasks.update(
                task_id,
                status="waiting_approval",
                output_result=result.output_result,
                total_tokens=context.total_tokens,
                input_tokens=context.input_tokens,
                output_tokens=context.output_tokens,
                total_cost_usd=context.total_cost_usd,
                latency_ms=latency_ms,
            )

    async def resolve_approval(
        self,
        task_id: str,
        *,
        decision: str,
        comment: str | None = None,
        patch_ids: list[str] | None = None,
    ) -> TaskRead:
        """人工审批：approve → 任务 completed；reject → 任务 cancelled。"""
        if decision not in {"approve", "reject"}:
            raise ValueError("decision 必须是 approve 或 reject")
        task = await self.get_task(task_id)
        if task.status != "waiting_approval":
            raise InvalidTransitionError(
                f"任务 {task_id} 当前状态为 {task.status}，无法提交审批"
            )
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
            status="ok" if decision == "approve" else "error",
            attrs={
                "task_id": task_id,
                "decision": decision,
                "review_status": review_status,
                "comment": comment,
            },
        )
        return await self.get_task(task_id)

    async def _finalize_success(
        self,
        task_id: str,
        context: TaskContext,
        result: ProfileResult,
        latency_ms: int,
    ) -> None:
        # 证据落库 → 引用落库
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
                status="completed",
                output_result=result.output_result,
                total_tokens=context.total_tokens,
                input_tokens=context.input_tokens,
                output_tokens=context.output_tokens,
                total_cost_usd=context.total_cost_usd,
                latency_ms=latency_ms,
                completed_at=utcnow(),
            )

    async def _finalize_failure(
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
                status="failed",
                error_message=error_message,
                total_tokens=context.total_tokens,
                input_tokens=context.input_tokens,
                output_tokens=context.output_tokens,
                total_cost_usd=context.total_cost_usd,
                latency_ms=latency_ms,
                completed_at=utcnow(),
            )

    # ------------------------------------------------------------------ 查询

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

    def close_stream(self, task_id: str, *, event: str = "done", data: dict[str, Any] | None = None) -> None:
        self.stream.close(task_id, event=event, data=data)


__all__ = [
    "TaskManager",
    "AppProfile",
    "ProfileResult",
    "TaskNotFoundError",
]
