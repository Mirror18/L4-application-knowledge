"""FastAPI 核心应用工厂：生命周期管理、Trace 中间件、路由挂载与统一错误处理。"""

from __future__ import annotations

import asyncio
import logging
import os

import sys
from pathlib import Path

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app_server.api import (
    routes_coding,
    routes_internal,
    routes_rag,
    routes_research,
    routes_spaces,
    routes_tasks,
)
from app_server.api.deps import AppState
from app_server.api.errors import error_response
from app_server.apps.coding import CodingProfile
from app_server.apps.rag import RagProfile
from app_server.apps.research import ResearchProfile
from app_server.clients import create_clients
from app_server.config import Settings, ensure_runtime_dirs, load_settings
from app_server.core.messaging import RabbitMQEventBus
from app_server.core.orchestrator import EventStream, TaskManager
from app_server.core.spaces import SpaceEngine
from app_server.core.store import create_database
from app_server.trace import Tracer

logger = logging.getLogger(__name__)


def _new_trace_id() -> str:
    """与 `app_server.trace.new_trace_id` 保持同一格式，避免 L4 内部两套 trace_id 形态。"""
    from app_server.trace import new_trace_id

    return new_trace_id()


async def _build_state(
    settings: Settings,
    *,
    orchestrator: Any = None,
    coding_sandbox: Any = None,
) -> AppState:
    """构造运行时状态：数据库、空间引擎、客户端、任务管理器与三大 Profile。"""
    ensure_runtime_dirs(settings)
    database = create_database(settings.database_url, schema=settings.db_schema)
    await database.init()
    clients = create_clients(settings)
    space_engine = SpaceEngine(database, settings, llm_client=clients.l1 or clients.llm)
    stream = EventStream()
    messaging: RabbitMQEventBus | None = None
    if settings.mq_url:
        messaging = RabbitMQEventBus(settings.mq_url)

        def _publish_hook(task_id: str, stream_event: Any) -> None:
            import asyncio

            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                return
            loop.create_task(
                messaging.publish_task_event(
                    task_id, stream_event.event, stream_event.data, stream_event.ts
                )
            )

        stream.set_publish_hook(_publish_hook)
    tracer = Tracer(settings.trace_dir)
    task_manager = TaskManager(
        database=database,
        settings=settings,
        clients=clients,
        stream=stream,
        tracer=tracer,
        orchestrator=orchestrator,
    )
    task_manager.register_profile("rag", RagProfile(space_engine, settings))
    task_manager.register_profile(
        "research", ResearchProfile(space_engine=space_engine, settings=settings)
    )
    task_manager.register_profile(
        "coding",
        CodingProfile(
            space_engine=space_engine, settings=settings, sandbox=coding_sandbox
        ),
    )
    return AppState(
        settings=settings,
        database=database,
        space_engine=space_engine,
        task_manager=task_manager,
        stream=stream,
        clients=clients,
        tracer=tracer,
        messaging=messaging,
    )


def create_app(
    settings: Settings | None = None,
    *,
    state: AppState | None = None,
    orchestrator: Any = None,
    coding_sandbox: Any = None,
) -> FastAPI:
    """创建 FastAPI 应用。

    Args:
        settings: 可选配置（缺省从环境变量加载）。
        state: 可选注入的 `AppState`（测试用）。
        orchestrator: 可选注入任务编排器（测试替身；缺省走 L3 工作流编排）。
        coding_sandbox: 可选注入 Coding 沙箱替身（测试用；缺省委托 L2 test_runner）。
    """
    resolved_settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runtime = state or await _build_state(
            resolved_settings, orchestrator=orchestrator, coding_sandbox=coding_sandbox
        )
        mq_start_task = None
        if getattr(runtime, "messaging", None) is not None:
            async def _on_remote_event(payload: dict[str, Any]) -> None:
                if payload.get("origin") == runtime.messaging.instance_id:
                    return
                runtime.stream.publish_local(
                    str(payload.get("task_id") or ""),
                    str(payload.get("event") or "message"),
                    payload.get("data") or {},
                    ts=payload.get("ts"),
                )

            async def _start_messaging_resilient() -> None:
                while True:
                    try:
                        await runtime.messaging.start(_on_remote_event)
                        return
                    except Exception as exc:  # noqa: BLE001
                        logger.warning(
                            "event=degrade component=rabbitmq reason=connect_failed action=retry_in_5s error=%s",
                            exc,
                        )
                        await asyncio.sleep(5)

            mq_start_task = asyncio.create_task(_start_messaging_resilient())
        app.state.runtime = runtime
        try:
            yield
        finally:
            if mq_start_task is not None:
                mq_start_task.cancel()
                try:
                    await mq_start_task
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass
            if getattr(runtime, "messaging", None) is not None:
                await runtime.messaging.stop()
            if state is None:
                await runtime.clients.aclose()
                await runtime.database.close()

    _root = str(Path(__file__).resolve().parents[3])
    if _root not in sys.path: sys.path.insert(0, _root)
    from platform_bridge.log_config import install_fastapi_trace_middleware

    app = FastAPI(
        title="AICoding L4 Application & Knowledge Layer",
        description="Unified Platform for Deep Research, Coding Agent, and Multi-Space RAG",
        version="0.1.0",
        lifespan=lifespan,
    )
    _traced_app = install_fastapi_trace_middleware(app, layer="L4", service="l4-app")
    if _traced_app is not None:
        app = _traced_app
    # 微服务模式（AICODING_CORS_STANDALONE=false）下 CORS 收口到 api-gateway，避免双头
    if os.environ.get("AICODING_CORS_STANDALONE", "true").lower() != "false":
        app.add_middleware(
            CORSMiddleware,
            allow_origins=["*"],
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def trace_middleware(request: Request, call_next):
        trace_id = request.headers.get("X-Trace-Id")
        if not trace_id:
            trace_id = _new_trace_id()
        request.state.trace_id = trace_id
        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        return response

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        return error_response(
            500, str(exc), code="internal_error", error_type="internal_error"
        )

    @app.get("/healthz", tags=["System"])
    async def healthz() -> dict[str, Any]:
        """契约健康检查端点。"""
        return {"status": "ok"}

    @app.get("/v1/system/info", tags=["System"])
    async def system_info(request: Request) -> dict[str, Any]:
        """运行时信息：模式、下游地址与配置摘要（不泄漏密钥）。"""
        runtime: AppState = request.app.state.runtime
        s = runtime.settings
        return {
            "version": "0.1.0",
            "llm_mode": s.llm_mode,
            "sandbox_mode": s.sandbox_mode,
            "search_provider": s.search_provider,
            "orchestrator_mode": s.orchestrator_mode,
            "default_model": s.default_model,
            "gateway_url": s.gateway_url,
            "agent_url": s.agent_url,
            "workflow_url": s.workflow_url,
            "retrieval_top_k": s.retrieval_top_k,
            "usd_to_rmb_rate": s.usd_to_rmb_rate,
            "trace_dir": str(s.trace_dir),
        }

    @app.get("/v1/system/downstream", tags=["System"])
    async def downstream_health(request: Request) -> dict[str, Any]:
        """规范化探测 L1/L2/L3 可达性：统一返回 status/ok/url/latency_ms/error 字段。"""
        import time as _time

        runtime: AppState = request.app.state.runtime
        s = runtime.settings
        trace_id = getattr(request.state, "trace_id", None)
        checks = {
            "l1": (s.gateway_url, runtime.clients.l1),
            "l2": (s.agent_url, runtime.clients.l2),
            "l3": (s.workflow_url, runtime.clients.l3),
        }
        services: dict[str, Any] = {}
        for name, (url, client) in checks.items():
            started = _time.perf_counter()
            if client is None:
                services[name] = {
                    "service": name,
                    "url": url,
                    "status": "mock_or_disabled",
                    "ok": False,
                    "latency_ms": 0.0,
                }
                continue
            try:
                if name == "l1":
                    models = await client.models(trace_id=trace_id)
                    entry: dict[str, Any] = {
                        "service": name,
                        "url": url,
                        "status": "ok",
                        "ok": True,
                        "models": models,
                    }
                else:
                    data = await client.health(trace_id=trace_id)
                    entry = {
                        "service": name,
                        "url": url,
                        "status": "ok",
                        "ok": True,
                        "detail": data,
                    }
            except Exception as exc:  # noqa: BLE001 - 探测失败按不可达返回
                entry = {
                    "service": name,
                    "url": url,
                    "status": "unavailable",
                    "ok": False,
                    "error": str(exc)[:200],
                }
            entry["latency_ms"] = round((_time.perf_counter() - started) * 1000.0, 2)
            services[name] = entry
        overall = "ok" if all(item.get("ok") for item in services.values()) else "degraded"
        return {
            "checked_at": _time.strftime("%Y-%m-%dT%H:%M:%SZ", _time.gmtime()),
            "overall": overall,
            "services": services,
            "l1": services["l1"],
            "l2": services["l2"],
            "l3": services["l3"],
        }

    app.include_router(routes_spaces.router)
    app.include_router(routes_internal.router)
    app.include_router(routes_tasks.router)
    app.include_router(routes_rag.router)
    app.include_router(routes_research.router)
    app.include_router(routes_coding.router)
    return app


app = create_app()
