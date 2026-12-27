"""任务编排与事件流入口。

`TaskOrchestrator` / `OrchestrationOutcome` / `WORKFLOW_*` 是 L4 对外的通用编排端口，
具体实现（L3 适配器、进程内适配器或自定义适配层）可自由替换。
"""

from app_server.core.orchestrator.event_stream import EventStream, StreamEvent
from app_server.core.orchestrator.runtime import Runtime, StepHandle
from app_server.core.orchestrator.port import (
    OrchestrationOutcome,
    TaskOrchestrator,
    WORKFLOW_APPROVAL,
    WORKFLOW_DIRECT,
)
from app_server.core.orchestrator.orchestrator import L3TaskOrchestrator
from app_server.core.orchestrator.local_orchestrator import LocalTaskOrchestrator
from app_server.core.orchestrator.state import (
    InvalidTransitionError,
    TaskContext,
    utcnow,
)
from app_server.core.orchestrator.task_manager import (
    AppProfile,
    ProfileResult,
    TaskManager,
    TaskNotFoundError,
)

__all__ = [
    "EventStream",
    "StreamEvent",
    "Runtime",
    "StepHandle",
    "TaskContext",
    "TaskManager",
    "TaskNotFoundError",
    "AppProfile",
    "ProfileResult",
    "InvalidTransitionError",
    "utcnow",
    "L3TaskOrchestrator",
    "LocalTaskOrchestrator",
    "OrchestrationOutcome",
    "TaskOrchestrator",
    "WORKFLOW_APPROVAL",
    "WORKFLOW_DIRECT",
]
