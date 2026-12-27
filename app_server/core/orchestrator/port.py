"""任务编排通用端口（Port）：L4 核心只依赖此协议，不依赖具体编排实现。

任意编排后端（L3 工作流引擎、L4 进程内轻量编排、其他工作流引擎）只要实现
`TaskOrchestrator` 即可通过配置替换；适配层负责协议转换与自身细节。

`WORKFLOW_DIRECT` / `WORKFLOW_APPROVAL` 是 L4 交给编排器的**逻辑编排模式**，
具体工作流 ID 由适配层自行映射（例如 L3 适配器可通过配置覆盖）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

WORKFLOW_DIRECT = "wf_l4_task"
WORKFLOW_APPROVAL = "wf_l4_task_approval"


@dataclass
class OrchestrationOutcome:
    """一次编排启动的结果摘要。"""

    run_id: str | None
    status: str  # COMPLETED / SUSPENDED / FAILED / CANCELLED / ...
    error: str | None = None


class TaskOrchestrator(Protocol):
    """L4 任务编排器端口（可自由替换实现）。"""

    async def ensure_workflows(self) -> None: ...

    async def start(
        self, task: Any, *, workflow_id: str, trace_id: str
    ) -> OrchestrationOutcome: ...

    async def approve(
        self, task: Any, *, decision: str, comment: str | None
    ) -> None: ...

    async def cancel(self, task: Any) -> None: ...


__all__ = [
    "OrchestrationOutcome",
    "TaskOrchestrator",
    "WORKFLOW_APPROVAL",
    "WORKFLOW_DIRECT",
]
