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

# 合法状态迁移矩阵
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"running", "cancelled", "failed"},
    "running": {"waiting_approval", "completed", "failed", "cancelled"},
    "waiting_approval": {"running", "completed", "failed", "cancelled"},
    "completed": set(),
    "failed": {"running"},  # 允许人工重试
    "cancelled": set(),
}


class InvalidTransitionError(ValueError):
    """非法状态迁移。"""


def can_transition(current: str, target: str) -> bool:
    return target in ALLOWED_TRANSITIONS.get(current, set())


def assert_transition(current: str, target: str) -> None:
    if not can_transition(current, target):
        raise InvalidTransitionError(f"任务状态不允许从 {current} 迁移到 {target}")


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
    "ALLOWED_TRANSITIONS",
    "InvalidTransitionError",
    "can_transition",
    "assert_transition",
]
