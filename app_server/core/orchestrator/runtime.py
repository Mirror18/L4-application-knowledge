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
from app_server.core.context_budget import BudgetedContext, build_budget
from app_server.core.evidence import (
    EvidenceCollector,
    NLIVerifier,
    VerificationReport,
    Verifier,
)
from app_server.core.evidence.entailment import apply_entailment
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
        # 模型能力（延迟探测）：context_window 由 L1 `/models` 提供，缺失时走配置/默认降级
        self._model_capability: dict[str, Any] | None = None
        self._capability_checked = False
        # 本次任务内累积的降级记录（写入步骤/任务 extras）
        self.degradation: list[dict[str, str]] = []
        self.budget: BudgetedContext | None = None
        # 语义校验器（NLI 默认开启；格式层仍由 self.verifier 必做）
        self.entailment_verifier = None

    # ------------------------------------------------------------------ 能力探测

    async def ensure_model_capability(self) -> dict[str, Any]:
        """探测模型能力（context_window / max_output_tokens），缺失时显式降级。"""
        if self._capability_checked:
            return self._model_capability or {}
        self._capability_checked = True
        catalog: list[dict[str, Any]] = []
        l1 = getattr(self.clients, "l1", None) or self.clients.llm
        try:
            if hasattr(l1, "model_catalog"):
                catalog = await l1.model_catalog(trace_id=self.trace_id)
        except Exception as exc:  # noqa: BLE001 - 能力探测失败不阻断主流程
            import logging

            logging.getLogger(__name__).warning(
                "model_capability_probe_failed event=degrade component=context_budget "
                "reason=%s fallback=config_or_default trace_id=%s",
                str(exc)[:200],
                self.trace_id,
            )
        model = self.settings.default_model
        self._model_capability = next(
            (item for item in catalog if str(item.get("id")) == model), {}
        )
        return self._model_capability

    async def prepare_budget(self, *, max_tokens: int | None = None) -> BudgetedContext:
        """构造上下文预算（读 L1 模型窗口，缺失则用配置/默认值并记降级）。"""
        capability = await self.ensure_model_capability()
        budget = build_budget(
            context_window=capability.get("context_length"),
            max_tokens=max_tokens,
            settings=self.settings,
        )
        self.budget = budget
        self._record_degradation(budget.degraded)
        return budget

    def _record_degradation(self, entries: list[dict[str, str]]) -> None:
        for entry in entries:
            if entry not in self.degradation:
                self.degradation.append(entry)
        # 同步到上下文，供 TaskManager 落库（tasks.degraded）
        self.context.extras["degraded"] = list(self.degradation)
        self.emit("degraded", {"entries": list(self.degradation)})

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
        budget = self.budget or await self.prepare_budget(max_tokens=max_tokens)
        estimated = sum(budget.count(str(m.get("content") or "")) for m in messages)
        result = await self.clients.llm.chat(
            messages,
            model=model or self.settings.default_model,
            temperature=temperature,
            max_tokens=max_tokens,
            trace_id=self.trace_id,
            parent_span_id=llm_span_id,
        )
        # 用 L1 返回的实际 prompt_tokens 校准下一次的估算系数
        if result.prompt_tokens > 0:
            budget.calibrate(estimated, result.prompt_tokens)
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
        """对文本执行反幻觉校验（格式层）。"""
        return self.verifier.verify_citations(text, evidence_pool=self.collector)

    async def verify_entailment(self, report: VerificationReport) -> VerificationReport:
        """在格式层之上附加语义校验（NLI 默认开启）。

        配置 `AICODING_VERIFY_MODE=format` 时跳过语义层；
        失败/超时/无 rerank 能力时降级为只做格式层，并写日志 + 标记 `entailment_degraded`。
        """
        if self.settings.verify_mode == "format":
            return report
        if self.entailment_verifier is None:
            l1 = getattr(self.clients, "l1", None) or self.clients.llm
            model = getattr(self.settings, "rerank_model", "") or ""
            if not model:
                import logging

                logging.getLogger(__name__).warning(
                    "entailment_skipped event=degrade component=entailment "
                    "reason=rerank_model_not_configured fallback=format_only trace_id=%s",
                    self.trace_id,
                )
                report.entailment_degraded = True
                report.entailment_reason = "rerank_model_not_configured"
                self._record_degradation(
                    [
                        {
                            "component": "entailment",
                            "reason": "rerank_model_not_configured",
                            "fallback": "format_only",
                        }
                    ]
                )
                return report
            self.entailment_verifier = NLIVerifier(
                l1, model=model, threshold=self.settings.nli_threshold
            )
        report = await apply_entailment(
            self.entailment_verifier, report, self.collector, trace_id=self.trace_id
        )
        if report.entailment_degraded:
            self._record_degradation(
                [
                    {
                        "component": "entailment",
                        "reason": report.entailment_reason or "unknown",
                        "fallback": "format_only",
                    }
                ]
            )
        return report

    def sanitize(self, text: str) -> tuple[str, VerificationReport]:
        """净化文本（未验证角标替换为 `[未验证]`）。"""
        return self.verifier.sanitize(text, evidence_pool=self.collector)

    async def verify_and_sanitize(self, text: str) -> tuple[str, VerificationReport]:
        """格式校验 + 净化 + 语义校验（NLI 默认开启，降级只做格式层）。"""
        cleaned, report = self.verifier.sanitize(text, evidence_pool=self.collector)
        report = await self.verify_entailment(report)
        return cleaned, report


__all__ = ["Runtime", "StepHandle"]
