"""测试替身：模拟 L3 工作流编排（状态机 + 审批），不发起真实 HTTP。"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app_server.apps.coding.sandbox_runner import SandboxResult
from app_server.core.orchestrator import OrchestrationOutcome, WORKFLOW_APPROVAL


class FakeOrchestrator:
    """进程内编排替身：按 L3 工作流语义驱动 L4 的回调方法。

    - `start`: 调用 `TaskManager.execute_profile`，根据是否需审批返回
      COMPLETED / SUSPENDED / FAILED；
    - `approve`: 调用 `TaskManager.finalize_decision` 落定审批结果；
    - `cancel`: 仅记录（状态由 TaskManager.cancel_task 更新）。
    """

    def __init__(self) -> None:
        self.manager: Any = None
        self.runs: dict[str, str] = {}
        self.cancelled: list[str] = []
        self.workflows: set[str] = set()

    def bind(self, manager: Any) -> None:
        self.manager = manager

    async def ensure_workflows(self) -> None:
        self.workflows.update({"wf_l4_task", WORKFLOW_APPROVAL})

    async def start(
        self, task: Any, *, workflow_id: str, trace_id: str
    ) -> OrchestrationOutcome:
        run_id = f"run_fake_{task.id}"
        self.runs[run_id] = task.id
        try:
            summary = await self.manager.execute_profile(task.id)
        except Exception as exc:  # noqa: BLE001 - 模拟 L3 将失败步骤置 FAILED
            return OrchestrationOutcome(run_id=run_id, status="FAILED", error=str(exc))
        if workflow_id == WORKFLOW_APPROVAL and summary.get("requires_approval"):
            return OrchestrationOutcome(run_id=run_id, status="SUSPENDED")
        return OrchestrationOutcome(run_id=run_id, status="COMPLETED")

    async def approve(
        self, task: Any, *, decision: str, comment: str | None
    ) -> None:
        await self.manager.finalize_decision(
            task.id, decision=decision, comment=comment
        )

    async def cancel(self, task: Any) -> None:
        run_id = getattr(task, "l3_run_id", None) or f"run_fake_{task.id}"
        self.cancelled.append(run_id)


class ContentSandbox:
    """测试用沙箱替身：按 workdir 中文件内容判定 passed/failed（不执行真实命令）。"""

    def __init__(self, check=None) -> None:
        self.check = check or (lambda workdir: SandboxResult(
            status="passed", output="stub passed", exit_code=0, command="pytest -q"
        ))
        self.calls: list[tuple[str, object, str | None]] = []

    async def run_tests(self, workdir, *, command=None, trace_id=None, parent_span_id=None):
        self.calls.append((str(workdir), command, trace_id))
        return self.check(Path(workdir))


def ops_content_check(workdir: Path) -> SandboxResult:
    """通用内容判定替身：遇到典型 bug 代码返回 failed，否则 passed。"""
    buggy_markers = ("return a - b", "return a * b", "1 + rate")
    for path in sorted(workdir.rglob("*.py")):
        try:
            content = path.read_text(encoding="utf-8")
        except OSError:
            continue
        if any(marker in content for marker in buggy_markers):
            return SandboxResult(
                status="failed",
                output=f"FAILED {path.name}\nassert failed",
                exit_code=1,
                command="pytest -q",
            )
    return SandboxResult(status="passed", output="1 passed", exit_code=0, command="pytest -q")


__all__ = ["FakeOrchestrator", "ContentSandbox", "ops_content_check"]
