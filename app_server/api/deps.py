"""API 依赖注入：从 app.state 取运行时组件。"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fastapi import Request

from app_server.clients import ServiceClients
from app_server.config import Settings
from app_server.core.orchestrator import EventStream, TaskManager
from app_server.core.spaces import SpaceEngine
from app_server.core.store import Database
from app_server.trace import Tracer


@dataclass
class AppState:
    """应用级共享状态（在 lifespan 中初始化）。"""

    settings: Settings
    database: Database
    space_engine: SpaceEngine
    task_manager: TaskManager
    stream: EventStream
    clients: ServiceClients
    tracer: Tracer
    messaging: Any = None
    extras: dict[str, Any] = field(default_factory=dict)


def get_state(request: Request) -> AppState:
    state = getattr(request.app.state, "runtime", None)
    if state is None:  # pragma: no cover - 生命周期外调用属编程错误
        raise RuntimeError("AppState 未初始化（lifespan 尚未启动）")
    return state


__all__ = ["AppState", "get_state"]
