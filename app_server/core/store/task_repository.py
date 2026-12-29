"""任务、步骤、引用、补丁与 RAG 会话仓储。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app_server.core.models.diff import DiffPatch
from app_server.core.models.evidence import Citation
from app_server.core.models.ids import new_id
from app_server.core.models.task import TaskCreate, TaskRead, TaskStepEvent
from app_server.core.store.mappers import (
    _apply_entailment,
    _encode_arg,
    _stringify,
    citation_to_model,
    patch_to_model,
    task_step_to_event,
    task_to_read,
)
from app_server.core.store.tables import (
    ChatMessageRow,
    ChatThreadRow,
    ChatThreadSpaceRow,
    CitationRow,
    DiffPatchRow,
    EvidenceRow,
    TaskDegradationRow,
    TaskParamRow,
    TaskRow,
    TaskStepArgumentRow,
    TaskStepRow,
    utcnow,
)


class TaskRepository:
    """任务、步骤、引用与补丁仓储。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, payload: TaskCreate, *, trace_id: str, task_id: str | None = None) -> TaskRead:
        from app_server.core.models.ids import new_span_id

        params = dict(payload.input_params or {})
        # 主查询列：优先 query，其次 topic/instruction（后两者仍保留在 task_params 供 Profile 读取）
        query = str(
            params.pop("query", "")
            or params.get("topic")
            or params.get("instruction")
            or ""
        )
        target_space_id = params.pop("target_space_id", None)
        task_mode = str(params.pop("task_mode", None) or payload.app_type or "research")
        max_depth = int(params.pop("max_depth", 3) or 3)
        row = TaskRow(
            id=task_id or new_id("task"),
            app_type=payload.app_type,
            title=payload.title,
            status="pending",
            query=query,
            target_space_id=target_space_id,
            task_mode=task_mode,
            max_depth=max_depth,
            trace_id=trace_id,
            span_id=new_span_id(),
            created_at=utcnow(),
        )
        self.session.add(row)
        await self.session.flush()
        for key, value in params.items():
            ptype, encoded = _encode_arg(value)
            self.session.add(
                TaskParamRow(
                    task_id=row.id,
                    param_key=str(key),
                    param_type=ptype,
                    param_value=encoded,
                )
            )
        await self.session.flush()
        return task_to_read(row, params=await self._params(row.id))

    async def get(self, task_id: str, *, with_citations: bool = True) -> TaskRead | None:
        row = await self.session.get(TaskRow, task_id)
        if row is None:
            return None
        citations: list[Citation] = []
        if with_citations:
            stmt = (
                select(CitationRow)
                .where(CitationRow.task_id == task_id)
                .order_by(CitationRow.citation_index)
            )
            citation_rows = (await self.session.execute(stmt)).scalars().all()
            evidence_rows = {}
            if citation_rows:
                ev_ids = [c.evidence_id for c in citation_rows]
                ev_stmt = select(EvidenceRow).where(EvidenceRow.id.in_(ev_ids))
                for ev in (await self.session.execute(ev_stmt)).scalars().all():
                    evidence_rows[ev.id] = ev
            citations = [
                citation_to_model(c, evidence_rows.get(c.evidence_id))
                for c in citation_rows
            ]
        return task_to_read(
            row,
            citations,
            params=await self._params(task_id),
            degradations=await self._degradations(task_id),
        )

    async def _params(self, task_id: str) -> list[TaskParamRow]:
        stmt = select(TaskParamRow).where(TaskParamRow.task_id == task_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def _degradations(self, task_id: str) -> list[TaskDegradationRow]:
        stmt = (
            select(TaskDegradationRow)
            .where(TaskDegradationRow.task_id == task_id)
            .order_by(TaskDegradationRow.seq)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def list(
        self,
        *,
        app_type: str | None = None,
        status: str | None = None,
        limit: int = 50,
    ) -> list[TaskRead]:
        stmt = select(TaskRow).order_by(desc(TaskRow.created_at)).limit(limit)
        if app_type:
            stmt = stmt.where(TaskRow.app_type == app_type)
        if status:
            stmt = stmt.where(TaskRow.status == status)
        rows = (await self.session.execute(stmt)).scalars().all()
        result: list[TaskRead] = []
        for row in rows:
            result.append(
                task_to_read(
                    row,
                    params=await self._params(row.id),
                    degradations=await self._degradations(row.id),
                )
            )
        return result

    async def update(self, task_id: str, **fields: Any) -> TaskRead | None:
        row = await self.session.get(TaskRow, task_id)
        if row is None:
            return None
        degradations = fields.pop("degraded", None)
        for key, value in fields.items():
            if hasattr(row, key):
                setattr(row, key, value)
        if degradations is not None:
            await self.set_degradations(task_id, degradations)
        await self.session.flush()
        return task_to_read(
            row,
            params=await self._params(task_id),
            degradations=await self._degradations(task_id),
        )

    async def set_degradations(self, task_id: str, entries: list[Any]) -> None:
        """整体替换任务降级明细（写入 task_degradations 子表 + 更新 is_degraded 标记）。"""
        await self.session.execute(
            delete(TaskDegradationRow).where(TaskDegradationRow.task_id == task_id)
        )
        seq = 0
        for entry in entries or []:
            if isinstance(entry, dict):
                component = str(entry.get("component") or "unknown")[:64]
                reason = str(entry.get("reason") or "")[:256]
                fallback = str(entry.get("fallback") or "")[:64]
            else:
                component, reason, fallback = "unknown", str(entry)[:256], ""
            self.session.add(
                TaskDegradationRow(
                    task_id=task_id,
                    seq=seq,
                    component=component,
                    reason=reason,
                    fallback=fallback,
                )
            )
            seq += 1
        row = await self.session.get(TaskRow, task_id)
        if row is not None:
            row.is_degraded = seq > 0
            row.degraded_at = utcnow() if seq > 0 else None
            if seq > 0:
                first = entries[0]
                row.degraded_reason = (
                    str(first.get("reason") or "")[:256]
                    if isinstance(first, dict)
                    else str(first)[:256]
                )
            else:
                row.degraded_reason = None
        await self.session.flush()

    async def add_step(
        self,
        *,
        task_id: str,
        step_name: str,
        step_type: str,
        step_index: int | None = None,
        parent_step_id: str | None = None,
        status: str = "running",
        input_payload: dict[str, Any] | None = None,
        output_payload: dict[str, Any] | None = None,
        step_id: str | None = None,
    ) -> TaskStepEvent:
        if step_index is None:
            max_index = await self.session.scalar(
                select(func.max(TaskStepRow.step_index)).where(TaskStepRow.task_id == task_id)
            )
            step_index = int(max_index) + 1 if max_index is not None else 0
        payload_in = input_payload or {}
        payload_out = output_payload or {}
        row = TaskStepRow(
            id=step_id or new_id("step"),
            task_id=task_id,
            parent_step_id=parent_step_id,
            step_index=step_index,
            step_name=step_name,
            step_type=step_type,
            status=status,
            action_target=_stringify(payload_in.get("target")) if payload_in.get("target") is not None else None,
            action_result=_stringify(payload_out.get("result")) if payload_out.get("result") is not None else None,
            started_at=utcnow(),
        )
        self.session.add(row)
        await self.session.flush()
        await self._replace_step_args(row.id, "input", payload_in)
        await self._replace_step_args(row.id, "output", payload_out)
        await self.session.flush()
        return task_step_to_event(row, await self._step_args(row.id))

    async def finish_step(
        self,
        task_id: str,
        step_id: str,
        *,
        status: str = "completed",
        output_payload: dict[str, Any] | None = None,
        tokens_used: int = 0,
        cost_usd: float = 0.0,
        latency_ms: int = 0,
    ) -> TaskStepEvent | None:
        row = await self.session.get(TaskStepRow, step_id)
        if row is None:
            return None
        row.status = status
        if output_payload is not None:
            if output_payload.get("result") is not None:
                row.action_result = _stringify(output_payload.get("result"))
            await self._replace_step_args(step_id, "output", output_payload)
        row.tokens_used = tokens_used
        row.cost_usd = cost_usd
        row.latency_ms = latency_ms
        row.finished_at = utcnow()
        await self.session.flush()
        return task_step_to_event(row, await self._step_args(step_id))

    async def _step_args(self, step_id: str) -> list[TaskStepArgumentRow]:
        stmt = select(TaskStepArgumentRow).where(TaskStepArgumentRow.step_id == step_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def _replace_step_args(
        self, step_id: str, direction: str, payload: dict[str, Any]
    ) -> None:
        """写入某方向（input/output）的步骤参数子表（先清后插）。"""
        await self.session.execute(
            delete(TaskStepArgumentRow).where(
                TaskStepArgumentRow.step_id == step_id,
                TaskStepArgumentRow.direction == direction,
            )
        )
        for key, value in (payload or {}).items():
            if direction == "input" and key == "target":
                continue
            if direction == "output" and key == "result":
                continue
            arg_type, encoded = _encode_arg(value)
            self.session.add(
                TaskStepArgumentRow(
                    step_id=step_id,
                    direction=direction,
                    arg_name=str(key)[:128],
                    arg_type=arg_type,
                    arg_value=encoded,
                )
            )

    async def list_steps(self, task_id: str) -> list[TaskStepEvent]:
        stmt = (
            select(TaskStepRow)
            .where(TaskStepRow.task_id == task_id)
            .order_by(TaskStepRow.step_index)
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        out: list[TaskStepEvent] = []
        for row in rows:
            out.append(task_step_to_event(row, await self._step_args(row.id)))
        return out

    async def add_citations(
        self,
        *,
        task_id: str,
        citations: list[dict[str, Any]],
    ) -> list[Citation]:
        """写入引用明细；同 citation_index 幂等覆盖。"""
        created: list[Citation] = []
        for item in citations:
            index = int(item["citation_index"])
            existing = (
                await self.session.execute(
                    select(CitationRow).where(
                        CitationRow.task_id == task_id,
                        CitationRow.citation_index == index,
                    )
                )
            ).scalars().first()
            if existing is not None:
                existing.evidence_id = item["evidence_id"]
                existing.claim_text = item.get("claim_text")
                existing.is_verified = bool(item.get("is_verified", True))
                existing.claim_supported = item.get("claim_supported")
                _apply_entailment(existing, item.get("entailment"))
                await self.session.flush()
                ev = await self.session.get(EvidenceRow, existing.evidence_id)
                created.append(citation_to_model(existing, ev))
                continue
            row = CitationRow(
                id=new_id("citation"),
                task_id=task_id,
                evidence_id=item["evidence_id"],
                citation_index=index,
                claim_text=item.get("claim_text"),
                is_verified=bool(item.get("is_verified", True)),
                claim_supported=item.get("claim_supported"),
                created_at=utcnow(),
            )
            _apply_entailment(row, item.get("entailment"))
            self.session.add(row)
            await self.session.flush()
            ev = await self.session.get(EvidenceRow, row.evidence_id)
            created.append(citation_to_model(row, ev))
        return created

    async def add_patch(
        self,
        *,
        task_id: str,
        file_path: str,
        unified_diff: str,
        original_code_snippet: str | None = None,
        modified_code_snippet: str | None = None,
        step_id: str | None = None,
        sandbox_status: str = "pending",
        sandbox_output: str | None = None,
        retry_count: int = 0,
        review_status: str = "pending",
        patch_id: str | None = None,
    ) -> DiffPatch:
        row = DiffPatchRow(
            id=patch_id or new_id("patch"),
            task_id=task_id,
            step_id=step_id,
            file_path=file_path,
            original_code_snippet=original_code_snippet,
            modified_code_snippet=modified_code_snippet,
            unified_diff=unified_diff,
            sandbox_status=sandbox_status,
            sandbox_output=sandbox_output,
            retry_count=retry_count,
            review_status=review_status,
            created_at=utcnow(),
        )
        self.session.add(row)
        await self.session.flush()
        return patch_to_model(row)

    async def get_patch(self, patch_id: str) -> DiffPatch | None:
        row = await self.session.get(DiffPatchRow, patch_id)
        return patch_to_model(row) if row else None

    async def list_patches(self, task_id: str) -> list[DiffPatch]:
        stmt = (
            select(DiffPatchRow)
            .where(DiffPatchRow.task_id == task_id)
            .order_by(DiffPatchRow.created_at)
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        return [patch_to_model(row) for row in rows]

    async def update_patch(self, patch_id: str, **fields: Any) -> DiffPatch | None:
        row = await self.session.get(DiffPatchRow, patch_id)
        if row is None:
            return None
        for key, value in fields.items():
            if hasattr(row, key):
                setattr(row, key, value)
        await self.session.flush()
        return patch_to_model(row)

    # ---- RAG 会话

    async def create_thread(
        self,
        *,
        title: str,
        selected_space_ids: list[str],
        thread_id: str | None = None,
    ) -> ChatThreadRow:
        row = ChatThreadRow(
            id=thread_id or new_id("thread"),
            title=title,
            created_at=utcnow(),
        )
        self.session.add(row)
        await self.session.flush()
        for space_id in selected_space_ids or []:
            self.session.add(
                ChatThreadSpaceRow(thread_id=row.id, space_id=space_id, created_at=utcnow())
            )
        await self.session.flush()
        return row

    async def thread_space_ids(self, thread_id: str) -> list[str]:
        """查询会话关联的空间 ID 列表（l4.chat_thread_spaces 关联表）。"""
        stmt = select(ChatThreadSpaceRow.space_id).where(
            ChatThreadSpaceRow.thread_id == thread_id
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_thread(self, thread_id: str) -> ChatThreadRow | None:
        return await self.session.get(ChatThreadRow, thread_id)

    async def list_threads(self) -> list[ChatThreadRow]:
        stmt = select(ChatThreadRow).order_by(desc(ChatThreadRow.created_at))
        return list((await self.session.execute(stmt)).scalars().all())

    async def add_message(
        self,
        *,
        thread_id: str,
        role: str,
        content: str,
        tokens_used: int = 0,
        cost_usd: float = 0.0,
        trace_id: str | None = None,
        message_id: str | None = None,
    ) -> ChatMessageRow:
        row = ChatMessageRow(
            id=message_id or new_id("message"),
            thread_id=thread_id,
            role=role,
            content=content,
            tokens_used=tokens_used,
            cost_usd=cost_usd,
            trace_id=trace_id,
            created_at=utcnow(),
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def list_messages(self, thread_id: str) -> list[ChatMessageRow]:
        stmt = (
            select(ChatMessageRow)
            .where(ChatMessageRow.thread_id == thread_id)
            .order_by(ChatMessageRow.created_at)
        )
        return list((await self.session.execute(stmt)).scalars().all())

