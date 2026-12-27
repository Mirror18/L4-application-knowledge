"""L4 进程内轻量编排适配器（Adapter）：实现 TaskOrchestrator 端口，脱离 L3 独立运行。

与 L3 适配器等价的语义（execute_profile / approve / cancel），但不需要外部
工作流引擎。用于 `AICODING_ORCHESTRATOR_MODE=local` 或作为其他编排引擎的
替换模板。
"""

from __future__ import annotations

from typing import Any

from app_server.core.orchestrator.port import (
    OrchestrationOutcome,
    TaskOrchestrator,
    WORKFLOW_APPROVAL,
    WORKFLOW_DIRECT,
)


class LocalTaskOrchestrator:
    """进程内编排实现：可自由替换 L3TaskOrchestrator。"""

    def __init__(self) -> None:
        self.manager: Any = None
        self.runs: dict[str, str] = {}
        self.cancelled: list[str] = []
        self.workflows: set[str] = set()

    def bind(self, manager: Any) -> None:
        """由 TaskManager 注入自身，避免循环依赖。"""
        self.manager = manager

    async def ensure_workflows(self) -> None:
        self.workflows.update({WORKFLOW_DIRECT, WORKFLOW_APPROVAL})

    async def start(
        self, task: Any, *, workflow_id: str, trace_id: str
    ) -> OrchestrationOutcome:
        if self.manager is None:
            raise RuntimeError("LocalTaskOrchestrator 尚未绑定 TaskManager")
        run_id = f"local_{task.id}"
        self.runs[run_id] = task.id
        try:
            summary = await self.manager.execute_profile(task.id)
        except Exception as exc:  # noqa: BLE001 - 与 L3 FAILED 语义一致
            return OrchestrationOutcome(run_id=run_id, status="FAILED", error=str(exc))
        if workflow_id == WORKFLOW_APPROVAL and summary.get("requires_approval"):
            return OrchestrationOutcome(run_id=run_id, status="SUSPENDED")
        return OrchestrationOutcome(run_id=run_id, status="COMPLETED")

    async def approve(
        self, task: Any, *, decision: str, comment: str | None
    ) -> None:
        if self.manager is None:
            raise RuntimeError("LocalTaskOrchestrator 尚未绑定 TaskManager")
        await self.manager.finalize_decision(task.id, decision=decision, comment=comment)

    async def cancel(self, task: Any) -> None:
        run_id = getattr(task, "l3_run_id", None) or f"local_{task.id}"
        self.cancelled.append(run_id)


__all__ = ["LocalTaskOrchestrator"]
