"""仓储行模型 ↔ 边界 Pydantic 模型的映射与键值编解码。"""

from __future__ import annotations

from typing import Any

from app_server.core.models.diff import DiffPatch
from app_server.core.models.evidence import Citation, EvidenceItem
from app_server.core.models.space import SpaceRead
from app_server.core.models.task import TaskRead, TaskStepEvent
from app_server.core.store.tables import (
    CitationRow,
    DiffPatchRow,
    EvidenceRow,
    SpaceRow,
    TaskDegradationRow,
    TaskParamRow,
    TaskRow,
    TaskStepArgumentRow,
    TaskStepRow,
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

