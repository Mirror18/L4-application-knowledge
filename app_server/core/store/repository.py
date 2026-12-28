"""数据仓储：ORM 行与 Pydantic 模型的转换及 CRUD。"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import delete, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app_server.core.models.diff import DiffPatch
from app_server.core.models.evidence import Citation, EvidenceItem
from app_server.core.models.ids import new_id
from app_server.core.models.space import SpaceCreate, SpaceRead
from app_server.core.models.task import TaskCreate, TaskRead, TaskStepEvent
from app_server.core.store.tables import (
    ArtifactRow,
    ChatMessageRow,
    ChatThreadRow,
    ChatThreadSpaceRow,
    ChunkRow,
    CitationRow,
    DiffPatchRow,
    EvidenceRow,
    SpaceRow,
    TaskDegradationRow,
    TaskParamRow,
    TaskRow,
    TaskStepArgumentRow,
    TaskStepRow,
    utcnow,
)


def _stringify(value: Any) -> str | None:
    """参数值转字符串（复杂结构按 JSON 序列化）。"""
    import json as _json

    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return _json.dumps(value, ensure_ascii=False)
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _apply_entailment(row: CitationRow, entailment: dict[str, Any] | None) -> None:
    """把边界 entailment 字典平铺写入强类型校验列。"""
    if not entailment:
        row.entailment_label = None
        row.entailment_score = None
        row.entailment_reason = None
        row.verifier_model = None
        return
    verdict = entailment.get("verdict")
    score = entailment.get("score")
    row.entailment_label = str(verdict)[:32] if verdict is not None else None
    row.entailment_score = float(score) if score is not None else None
    row.entailment_reason = str(entailment.get("reason") or "") or None
    row.verifier_model = str(entailment.get("verifier") or "")[:64] or None


# ------------------------------------------------------------------ 行 → 模型


def space_config_view(row: SpaceRow) -> dict[str, Any]:
    """边界兼容视图：平铺列聚合回旧 config 字典（对外形状不变）。"""
    return {
        "embedding_model": row.embedding_model,
        "embedding_dim": row.embedding_dim,
        "rerank_enabled": row.rerank_enabled,
        "rerank_model": row.rerank_model,
        "retrieval_top_k": row.retrieval_top_k,
        "chunk_size": row.chunk_size,
        "chunk_overlap": row.chunk_overlap,
        "dense_weight": float(row.dense_weight),
        "bm25_weight": float(row.bm25_weight),
        **({"keywords": row.keywords} if row.keywords else {}),
    }


def space_to_read(row: SpaceRow) -> SpaceRead:
    return SpaceRead(
        id=row.id,
        name=row.name,
        space_type=row.space_type,
        description=row.description,
        tenant_id=row.tenant_id,
        is_public=row.is_public,
        config=space_config_view(row),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def evidence_to_item(row: EvidenceRow) -> EvidenceItem:
    return EvidenceItem(
        id=row.id,
        space_id=row.space_id,
        artifact_id=row.artifact_id,
        chunk_id=row.chunk_id,
        source_type=row.source_type,  # type: ignore[arg-type]
        uri=row.uri,
        title=row.title,
        line_start=row.line_start,
        line_end=row.line_end,
        snippet=row.snippet,
        confidence=row.confidence,
        created_at=row.created_at,
    )


def citation_entailment_view(row: CitationRow) -> dict[str, Any] | None:
    """边界兼容视图：平铺校验列聚合回 entailment 字典（未校验时返回 None）。"""
    if row.entailment_label is None and row.entailment_score is None:
        return None
    return {
        "verdict": row.entailment_label,
        "score": float(row.entailment_score) if row.entailment_score is not None else 0.0,
        "reason": row.entailment_reason or "",
        "verifier": row.verifier_model or "",
    }


def citation_to_model(row: CitationRow, evidence: EvidenceRow | None = None) -> Citation:
    return Citation(
        id=row.id,
        task_id=row.task_id,
        evidence_id=row.evidence_id,
        citation_index=row.citation_index,
        claim_text=row.claim_text,
        is_verified=row.is_verified,
        claim_supported=row.claim_supported,
        entailment=citation_entailment_view(row),
        evidence=evidence_to_item(evidence) if evidence is not None else None,
    )


def task_step_to_event(
    row: TaskStepRow,
    args: list[TaskStepArgumentRow] | None = None,
) -> TaskStepEvent:
    """边界兼容视图：步骤参数子表聚合回 input_payload / output_payload 字典。"""
    input_payload: dict[str, Any] = {}
    output_payload: dict[str, Any] = {}
    for arg in args or []:
        target = input_payload if arg.direction == "input" else output_payload
        target[arg.arg_name] = _decode_arg(arg)
    if row.action_target and "target" not in input_payload:
        input_payload["target"] = row.action_target
    if row.action_result and "result" not in output_payload:
        output_payload["result"] = row.action_result
    return TaskStepEvent(
        task_id=row.task_id,
        step_id=row.id,
        parent_step_id=row.parent_step_id,
        step_index=row.step_index,
        step_name=row.step_name,
        step_type=row.step_type,
        status=row.status,  # type: ignore[arg-type]
        input_payload=input_payload,
        output_payload=output_payload,
        tokens_used=row.tokens_used or 0,
        cost_usd=float(row.cost_usd or 0),
        latency_ms=row.latency_ms or 0,
    )


def _decode_arg(arg: TaskStepArgumentRow) -> Any:
    """子表参数值解码（json 类型还原结构，其余按字符串返回）。"""
    import json as _json

    raw = arg.arg_value
    if raw is None:
        return None
    if arg.arg_type == "json":
        try:
            return _json.loads(raw)
        except (TypeError, ValueError):
            return raw
    if arg.arg_type == "int":
        try:
            return int(raw)
        except ValueError:
            return raw
    if arg.arg_type == "float":
        try:
            return float(raw)
        except ValueError:
            return raw
    if arg.arg_type == "bool":
        return str(raw).lower() in {"1", "true", "yes"}
    return raw


def _encode_arg(value: Any) -> tuple[str, str | None]:
    """参数值编码为 (arg_type, arg_value) 强类型列。"""
    import json as _json

    if isinstance(value, bool):
        return "bool", "true" if value else "false"
    if isinstance(value, int):
        return "int", str(value)
    if isinstance(value, float):
        return "float", str(value)
    if isinstance(value, (dict, list)):
        return "json", _json.dumps(value, ensure_ascii=False)
    if value is None:
        return "string", None
    return "string", str(value)


def task_input_params_view(
    row: TaskRow,
    params: list[TaskParamRow] | None = None,
) -> dict[str, Any]:
    """边界兼容视图：平铺列 + task_params 子表聚合回 input_params 字典。"""
    merged: dict[str, Any] = {}
    if row.query:
        merged["query"] = row.query
    if row.target_space_id:
        merged["target_space_id"] = row.target_space_id
    if row.max_depth:
        merged.setdefault("max_depth", row.max_depth)
    if row.task_mode:
        merged["task_mode"] = row.task_mode
    for item in params or []:
        merged[item.param_key] = _decode_typed(item.param_type, item.param_value)
    return merged


def _decode_typed(param_type: str, raw: str | None) -> Any:
    """按 param_type 解码强类型参数值。"""
    import json as _json

    if raw is None:
        return None
    if param_type == "json":
        try:
            return _json.loads(raw)
        except (TypeError, ValueError):
            return raw
    if param_type == "int":
        try:
            return int(raw)
        except ValueError:
            return raw
    if param_type == "float":
        try:
            return float(raw)
        except ValueError:
            return raw
    if param_type == "bool":
        return str(raw).lower() in {"1", "true", "yes"}
    return raw


def task_degraded_view(rows: list[TaskDegradationRow] | None = None) -> list[dict[str, Any]]:
    """边界兼容视图：降级明细子表聚合回 degraded 数组。"""
    return [
        {"component": r.component, "reason": r.reason, "fallback": r.fallback}
        for r in (rows or [])
    ]


def task_to_read(
    row: TaskRow,
    citations: list[Citation] | None = None,
    params: list[TaskParamRow] | None = None,
    degradations: list[TaskDegradationRow] | None = None,
) -> TaskRead:
    return TaskRead(
        id=row.id,
        app_type=row.app_type,
        title=row.title,
        status=row.status,
        input_params=task_input_params_view(row, params),
        output_result=row.output_result,
        total_tokens=row.total_tokens or 0,
        input_tokens=row.input_tokens or 0,
        output_tokens=row.output_tokens or 0,
        total_cost_usd=float(row.total_cost_usd or 0),
        latency_ms=row.latency_ms or 0,
        trace_id=row.trace_id,
        span_id=row.span_id,
        l3_run_id=row.l3_run_id,
        error_message=row.error_message,
        degraded=task_degraded_view(degradations),
        created_at=row.created_at,
        completed_at=row.completed_at,
        citations=citations or [],
    )


def patch_to_model(row: DiffPatchRow) -> DiffPatch:
    return DiffPatch(
        id=row.id,
        task_id=row.task_id,
        step_id=row.step_id,
        file_path=row.file_path,
        original_code_snippet=row.original_code_snippet,
        modified_code_snippet=row.modified_code_snippet,
        unified_diff=row.unified_diff,
        sandbox_status=row.sandbox_status,  # type: ignore[arg-type]
        sandbox_output=row.sandbox_output,
        retry_count=row.retry_count or 0,
        review_status=row.review_status,  # type: ignore[arg-type]
        reviewer_comment=row.reviewer_comment,
        created_at=row.created_at,
    )


# ------------------------------------------------------------------ 空间


class SpaceRepository:
    """知识空间仓储。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, payload: SpaceCreate, *, space_id: str | None = None) -> SpaceRead:
        now = utcnow()
        cfg = payload.config or {}
        row = SpaceRow(
            id=space_id or payload.id or new_id("space"),
            name=payload.name,
            space_type=payload.space_type,
            description=payload.description,
            tenant_id=payload.tenant_id,
            is_public=payload.is_public,
            embedding_model=str(cfg.get("embedding_model") or "qwen3-0.6b-embedding"),
            embedding_dim=int(cfg.get("embedding_dim") or 1024),
            rerank_enabled=bool(cfg.get("rerank_enabled", True)),
            rerank_model=str(cfg.get("rerank_model") or "qwen3-0.6b-rerank"),
            retrieval_top_k=int(cfg.get("retrieval_top_k") or 6),
            chunk_size=int(cfg.get("chunk_size") or 800),
            chunk_overlap=int(cfg.get("chunk_overlap") or 100),
            dense_weight=float(cfg.get("dense_weight") or 0.50),
            bm25_weight=float(cfg.get("bm25_weight") or 0.50),
            keywords=(str(cfg["keywords"]) if cfg.get("keywords") else None),
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        await self.session.flush()
        return space_to_read(row)

    async def get(self, space_id: str) -> SpaceRead | None:
        row = await self.session.get(SpaceRow, space_id)
        return space_to_read(row) if row else None

    async def list(self, *, tenant_id: str | None = None) -> list[SpaceRead]:
        stmt = select(SpaceRow).order_by(SpaceRow.created_at.desc())
        if tenant_id:
            stmt = stmt.where(SpaceRow.tenant_id == tenant_id)
        rows = (await self.session.execute(stmt)).scalars().all()
        return [space_to_read(row) for row in rows]

    async def delete(self, space_id: str) -> bool:
        row = await self.session.get(SpaceRow, space_id)
        if row is None:
            return False
        await self.session.delete(row)
        await self.session.flush()
        return True

    async def stats(self, space_id: str) -> dict[str, int]:
        """统计空间的资产、切片与证据数量。"""
        artifacts = await self.session.scalar(
            select(func.count()).select_from(ArtifactRow).where(ArtifactRow.space_id == space_id)
        )
        chunks = await self.session.scalar(
            select(func.count()).select_from(ChunkRow).where(ChunkRow.space_id == space_id)
        )
        evidences = await self.session.scalar(
            select(func.count()).select_from(EvidenceRow).where(EvidenceRow.space_id == space_id)
        )
        return {
            "artifacts": int(artifacts or 0),
            "chunks": int(chunks or 0),
            "evidences": int(evidences or 0),
        }


# ------------------------------------------------------------------ 资产 / 切片


class ArtifactRepository:
    """原始资产与切片仓储。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_artifact(
        self,
        *,
        space_id: str,
        uri: str,
        title: str,
        content_hash: str,
        raw_content: str,
        file_size_bytes: int = 0,
        metadata: dict[str, Any] | None = None,
        artifact_id: str | None = None,
    ) -> ArtifactRow:
        meta = metadata or {}
        row = ArtifactRow(
            id=artifact_id or new_id("artifact"),
            space_id=space_id,
            uri=uri,
            title=title,
            content_hash=content_hash,
            raw_content=raw_content,
            file_size_bytes=file_size_bytes,
            status="indexed",
            mime_type=str(meta.get("mime_type") or "text/plain"),
            source_url=meta.get("source_url"),
            author=meta.get("author"),
            char_count=int(meta.get("char_count") or len(raw_content or "")),
            kind=str(meta.get("kind") or "document"),
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def add_chunk(
        self,
        *,
        space_id: str,
        artifact_id: str,
        chunk_index: int,
        content: str,
        token_count: int,
        embedding: list[float],
        line_start: int | None = None,
        line_end: int | None = None,
        metadata: dict[str, Any] | None = None,
        chunk_id: str | None = None,
    ) -> ChunkRow:
        meta = metadata or {}
        row = ChunkRow(
            id=chunk_id or new_id("chunk"),
            space_id=space_id,
            artifact_id=artifact_id,
            chunk_index=chunk_index,
            content=content,
            token_count=token_count,
            line_start=line_start,
            line_end=line_end,
            embedding=list(embedding),
            section_title=meta.get("section_title"),
            chunk_strategy=str(meta.get("chunk_strategy") or "fixed_size"),
            prev_chunk_id=meta.get("prev_chunk_id"),
            next_chunk_id=meta.get("next_chunk_id"),
            kind=str(meta.get("kind") or "document"),
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def list_artifacts(self, space_id: str) -> list[ArtifactRow]:
        stmt = select(ArtifactRow).where(ArtifactRow.space_id == space_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def find_artifact_by_uri(self, space_id: str, uri: str) -> ArtifactRow | None:
        stmt = select(ArtifactRow).where(
            ArtifactRow.space_id == space_id, ArtifactRow.uri == uri
        )
        return (await self.session.execute(stmt)).scalars().first()

    async def delete_artifact_chunks(self, artifact_id: str) -> int:
        result = await self.session.execute(
            delete(ChunkRow).where(ChunkRow.artifact_id == artifact_id)
        )
        await self.session.flush()
        return int(result.rowcount or 0)

    async def search_chunks(
        self,
        space_ids: list[str],
        query_embedding: list[float],
        *,
        artifact_ids: list[str] | None = None,
        limit: int | None = None,
    ) -> list[tuple[ChunkRow, ArtifactRow, float]]:
        """在指定空间内用 pgvector 计算向量相似度（1 - cosine distance），并限制候选集大小。"""
        if not space_ids:
            return []
        distance = ChunkRow.embedding.cosine_distance(list(query_embedding)).label("distance")
        stmt = (
            select(ChunkRow, ArtifactRow, distance)
            .join(ArtifactRow, ArtifactRow.id == ChunkRow.artifact_id)
            .where(ChunkRow.space_id.in_(space_ids))
        )
        if artifact_ids:
            stmt = stmt.where(ChunkRow.artifact_id.in_(artifact_ids))
        stmt = stmt.order_by(distance)
        if limit is not None and limit > 0:
            stmt = stmt.limit(limit)
        result = await self.session.execute(stmt)
        return [
            (chunk, artifact, 1.0 - float(dist))
            for chunk, artifact, dist in result.all()
        ]

    async def list_chunks(
        self,
        space_id: str,
        *,
        artifact_id: str | None = None,
    ) -> list[ChunkRow]:
        stmt = select(ChunkRow).where(ChunkRow.space_id == space_id)
        if artifact_id:
            stmt = stmt.where(ChunkRow.artifact_id == artifact_id)
        stmt = stmt.order_by(ChunkRow.artifact_id, ChunkRow.chunk_index)
        return list((await self.session.execute(stmt)).scalars().all())


# ------------------------------------------------------------------ 证据


class EvidenceRepository:
    """证据池仓储：证据原文只增不改。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, item: EvidenceItem, *, evidence_id: str | None = None) -> EvidenceItem:
        existing = await self.session.get(EvidenceRow, evidence_id or item.id)
        if existing is not None:
            return evidence_to_item(existing)
        row = EvidenceRow(
            id=evidence_id or item.id,
            space_id=item.space_id,
            artifact_id=item.artifact_id,
            chunk_id=item.chunk_id,
            source_type=item.source_type,
            uri=item.uri,
            title=item.title,
            line_start=item.line_start,
            line_end=item.line_end,
            snippet=item.snippet,
            confidence=item.confidence,
            created_at=item.created_at or utcnow(),
        )
        self.session.add(row)
        await self.session.flush()
        return evidence_to_item(row)

    async def get(self, evidence_id: str) -> EvidenceItem | None:
        row = await self.session.get(EvidenceRow, evidence_id)
        return evidence_to_item(row) if row else None

    async def list_by_task(self, task_id: str) -> list[EvidenceItem]:
        stmt = (
            select(EvidenceRow)
            .join(CitationRow, CitationRow.evidence_id == EvidenceRow.id)
            .where(CitationRow.task_id == task_id)
            .order_by(CitationRow.citation_index)
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        return [evidence_to_item(row) for row in rows]

    async def list_by_ids(self, evidence_ids: list[str]) -> list[EvidenceItem]:
        if not evidence_ids:
            return []
        stmt = select(EvidenceRow).where(EvidenceRow.id.in_(evidence_ids))
        rows = (await self.session.execute(stmt)).scalars().all()
        return [evidence_to_item(row) for row in rows]

    async def delete_for_artifact(self, artifact_id: str) -> int:
        result = await self.session.execute(
            delete(EvidenceRow).where(EvidenceRow.artifact_id == artifact_id)
        )
        await self.session.flush()
        return int(result.rowcount or 0)

    async def count(self, space_id: str | None = None) -> int:
        stmt = select(func.count()).select_from(EvidenceRow)
        if space_id:
            stmt = stmt.where(EvidenceRow.space_id == space_id)
        return int(await self.session.scalar(stmt) or 0)


# ------------------------------------------------------------------ 任务 / 步骤 / 引用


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


class Repositories:
    """仓储聚合，便于在单个 session 内访问全部仓储。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.spaces = SpaceRepository(session)
        self.artifacts = ArtifactRepository(session)
        self.evidences = EvidenceRepository(session)
        self.tasks = TaskRepository(session)
