"""任务生命周期状态机与运行上下文。"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Literal

TaskStatus = Literal[
    "pending",
    "running",
    "waiting_approval",
    "completed",
    "failed",
    "cancelled",
]

class InvalidTransitionError(ValueError):
    """任务状态不允许该操作（兼容旧错误语义；状态机校验由 L3 负责）。"""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


@dataclass
class TaskContext:
    """任务运行上下文：贯穿 Profile 执行，汇总用量与证据。"""

    task_id: str
    app_type: str
    title: str
    trace_id: str
    input_params: dict[str, Any] = field(default_factory=dict)
    status: str = "pending"
    span_id: str = ""
    parent_span_id: str | None = None
    evidence: Any = None  # EvidenceCollector（避免循环导入）
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_cost_usd: float = 0.0
    step_count: int = 0
    extras: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utcnow)
    completed_at: datetime | None = None

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def record_usage(
        self,
        *,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        self.llm_calls += 1
        self.input_tokens += int(prompt_tokens or 0)
        self.output_tokens += int(completion_tokens or 0)
        self.total_cost_usd = round(self.total_cost_usd + float(cost_usd or 0.0), 8)

    def next_step_index(self) -> int:
        index = self.step_count
        self.step_count += 1
        return index


__all__ = [
    "TaskContext",
    "TaskStatus",
    "InvalidTransitionError",
    "utcnow",
]
