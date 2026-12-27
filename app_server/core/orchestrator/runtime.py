"""任务运行时（Runtime）：Profile 执行期访问内核能力的统一门面。

Profile 通过 Runtime 完成：步骤生命周期（DB + SSE）、LLM 调用与用量汇总、
证据收集与发布、反幻觉校验、Trace 落盘。这样 Profile 不需要了解数据库或 SSE 细节。
"""

from __future__ import annotations

import time
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from app_server.clients import ServiceClients
from app_server.clients.l1_gateway import LLMResult
from app_server.config import Settings
from app_server.core.evidence import EvidenceCollector, VerificationReport, Verifier
from app_server.core.models.evidence import EvidenceItem
from app_server.core.models.ids import new_id, new_span_id
from app_server.core.orchestrator.event_stream import EventStream
from app_server.core.orchestrator.state import TaskContext
from app_server.core.store.db import Database
from app_server.core.store.repository import Repositories
from app_server.trace import Tracer, tracer as global_tracer


@dataclass
class StepHandle:
    """一个执行步骤的句柄：累积用量、设置输出，退出时自动落库并广播。"""

    step_id: str
    name: str
    step_type: str
    step_index: int
    input_payload: dict[str, Any] = field(default_factory=dict)
    output_payload: dict[str, Any] = field(default_factory=dict)
    tokens_used: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0
    status: str = "running"
    span_id: str = ""

    def set_output(self, **fields: Any) -> None:
        self.output_payload.update(fields)

    def add_usage(self, *, tokens: int = 0, cost_usd: float = 0.0) -> None:
        self.tokens_used += int(tokens or 0)
        self.cost_usd = round(self.cost_usd + float(cost_usd or 0.0), 8)


class Runtime:
    """任务执行运行时。"""

    def __init__(
        self,
        *,
        context: TaskContext,
        database: Database,
        settings: Settings,
        clients: ServiceClients,
        stream: EventStream,
        tracer: Tracer | None = None,
    ) -> None:
        self.context = context
        self.database = database
        self.settings = settings
        self.clients = clients
        self.stream = stream
        self.tracer = tracer or global_tracer
        self.collector: EvidenceCollector = context.evidence or EvidenceCollector(
            database=database
        )
        self.context.evidence = self.collector
        if not self.context.span_id:
            self.context.span_id = new_span_id()
        self.verifier = Verifier(self.collector)
        self._step_stack: list[StepHandle] = []

    # ------------------------------------------------------------------ 基础

    @property
    def task_id(self) -> str:
        return self.context.task_id

    @property
    def trace_id(self) -> str:
        return self.context.trace_id

    @property
    def current_step(self) -> StepHandle | None:
        return self._step_stack[-1] if self._step_stack else None

    def emit(self, event: str, data: dict[str, Any] | None = None) -> None:
        self.stream.publish(self.task_id, event, data or {})

    def trace(
        self,
        name: str,
        *,
        kind: str = "app_task",
        span_id: str | None = None,
        parent_id: str | None = None,
        model: str | None = None,
        input_tokens: int = 0,
        output_tokens: int = 0,
        cost_usd: float = 0.0,
        latency_ms: int = 0,
        status: str = "ok",
        error: str | None = None,
        attrs: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """写入一条 L4 Trace 事件。"""
        return self.tracer.record_event(
            trace_id=self.trace_id,
            name=name,
            kind=kind,
            span_id=span_id,
            parent_id=parent_id,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            latency_ms=latency_ms,
            status=status,
            error=error,
            attrs={"task_id": self.task_id, **(attrs or {})},
        )

    # ------------------------------------------------------------------ 步骤

    @asynccontextmanager
    async def step(
        self,
        name: str,
        step_type: str,
        *,
        input_payload: dict[str, Any] | None = None,
        parent_step_id: str | None = None,
        emit_events: bool = True,
    ) -> AsyncIterator[StepHandle]:
        """步骤上下文：创建步骤记录 → 广播 running → 退出时落库并广播终态。"""
        step_index = self.context.next_step_index()
        step_id = new_id("step")
        started = time.perf_counter()
        handle = StepHandle(
            step_id=step_id,
            name=name,
            step_type=step_type,
            step_index=step_index,
            input_payload=dict(input_payload or {}),
            span_id=new_span_id(),
        )
        async with self.database.session() as session:
            repos = Repositories(session)
            await repos.tasks.add_step(
                task_id=self.task_id,
                step_name=name,
                step_type=step_type,
                step_index=step_index,
                parent_step_id=parent_step_id,
                status="running",
                input_payload=handle.input_payload,
                step_id=step_id,
            )
        if emit_events:
            self.emit(
                "step",
                {
                    "step_id": step_id,
                    "step_index": step_index,
                    "step_name": name,
                    "step_type": step_type,
                    "status": "running",
                },
            )
        self._step_stack.append(handle)
        try:
            yield handle
        except Exception as exc:
            handle.status = "failed"
            handle.latency_ms = int((time.perf_counter() - started) * 1000)
            handle.set_output(error=str(exc))
            await self._finish_step(handle, emit_events=emit_events)
            self.trace(
                name,
                kind="tool",
                span_id=handle.span_id,
                parent_id=self.context.span_id,
                latency_ms=handle.latency_ms,
                status="error",
                error=str(exc),
                attrs={"step_id": step_id, "step_type": step_type},
            )
            raise
        else:
            handle.latency_ms = int((time.perf_counter() - started) * 1000)
            if handle.status == "running":
                handle.status = "completed"
            await self._finish_step(handle, emit_events=emit_events)
            self.trace(
                name,
                kind="tool",
                span_id=handle.span_id,
                parent_id=self.context.span_id,
                latency_ms=handle.latency_ms,
                status="ok",
                attrs={"step_id": step_id, "step_type": step_type},
            )
        finally:
            if self._step_stack and self._step_stack[-1] is handle:
                self._step_stack.pop()

    async def _finish_step(self, handle: StepHandle, *, emit_events: bool = True) -> None:
        async with self.database.session() as session:
            repos = Repositories(session)
            await repos.tasks.finish_step(
                self.task_id,
                handle.step_id,
                status=handle.status,
                output_payload=handle.output_payload,
                tokens_used=handle.tokens_used,
                cost_usd=handle.cost_usd,
                latency_ms=handle.latency_ms,
            )
        if emit_events:
            self.emit(
                "step",
                {
                    "step_id": handle.step_id,
                    "step_index": handle.step_index,
                    "step_name": handle.name,
                    "step_type": handle.step_type,
                    "status": handle.status,
                    "output_payload": handle.output_payload,
                    "tokens_used": handle.tokens_used,
                    "cost_usd": handle.cost_usd,
                    "latency_ms": handle.latency_ms,
                },
            )

    # ------------------------------------------------------------------ LLM

    async def llm_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        step_name: str = "llm",
    ) -> LLMResult:
        """调用 L1（或 Mock）并汇总用量、发布指标事件、写 Trace。"""
        llm_span_id = new_span_id()
        llm_parent_id = (
            self.current_step.span_id if self.current_step is not None else self.context.span_id
        )
        result = await self.clients.llm.chat(
            messages,
            model=model or self.settings.default_model,
            temperature=temperature,
            max_tokens=max_tokens,
            trace_id=self.trace_id,
            parent_span_id=llm_span_id,
        )
        self.context.record_usage(
            prompt_tokens=result.prompt_tokens,
            completion_tokens=result.completion_tokens,
            cost_usd=result.cost_usd,
        )
        if self.current_step is not None:
            self.current_step.add_usage(
                tokens=result.total_tokens, cost_usd=result.cost_usd
            )
        self.emit(
            "metrics",
            {
                "llm_calls": self.context.llm_calls,
                "input_tokens": self.context.input_tokens,
                "output_tokens": self.context.output_tokens,
                "total_tokens": self.context.total_tokens,
                "total_cost_usd": self.context.total_cost_usd,
                "latency_ms": result.latency_ms,
            },
        )
        self.trace(
            step_name,
            kind="llm",
            span_id=llm_span_id,
            parent_id=llm_parent_id,
            model=result.model,
            input_tokens=result.prompt_tokens,
            output_tokens=result.completion_tokens,
            cost_usd=result.cost_usd,
            latency_ms=result.latency_ms,
        )
        return result

    # ------------------------------------------------------------------ 证据

    def add_evidence(self, item: EvidenceItem, *, citation_index: int | None = None) -> EvidenceItem:
        """加入证据池并广播 `evidence` 增量事件。"""
        stored = self.collector.add(item, citation_index=citation_index)
        index = self.collector.index_of(stored.id)
        self.emit(
            "evidence",
            {
                "citation_index": index,
                "evidence": stored.model_dump(mode="json"),
            },
        )
        return stored

    def add_retrieved(self, hits: list[Any], *, max_items: int | None = None) -> list[EvidenceItem]:
        """把检索命中批量转为证据加入证据池。"""
        added: list[EvidenceItem] = []
        limit = max_items if max_items is not None else len(hits)
        for hit in hits[:limit]:
            item = hit.to_evidence()
            added.append(self.add_evidence(item))
        return added

    async def persist_evidence(self) -> int:
        """把证据池写入数据库。"""
        return await self.collector.persist()

    def verify(self, text: str) -> VerificationReport:
        """对文本执行反幻觉校验。"""
        return self.verifier.verify_citations(text, evidence_pool=self.collector)

    def sanitize(self, text: str) -> tuple[str, VerificationReport]:
        """净化文本（未验证角标替换为 `[未验证]`）。"""
        return self.verifier.sanitize(text, evidence_pool=self.collector)


__all__ = ["Runtime", "StepHandle"]
