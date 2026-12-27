"""语义蕴含校验（EntailmentVerifier）：判断论断是否被其引用的证据支持。

设计约束：
- 格式校验（Verifier）仍是必做层；本模块是**可选的语义层**；
- `NLIVerifier` 默认开启：对每个「论断 → 证据原文」调用 L1 `/v1/rerank`
  取 relevance_score 作为 claim-evidence 支持分，低于阈值判 `unsupported`；
- `LLMEntailmentVerifier` 可选：经 L1 chat 输出结构化 verdict/reason；
- 结果**只标注不删改**：写入 `VerificationReport.citations[].claim_supported`；
- 任何失败/超时/无 rerank 能力都自动降级为「只做格式层」，
  且必须记 warning 日志 + 在报告中标 `entailment_degraded=true` 与 reason。
"""
from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from app_server.core.evidence.collector import EvidenceCollector
from app_server.core.evidence.verifier import CitationVerification, VerificationReport

logger = logging.getLogger(__name__)


@dataclass
class EntailmentVerdict:
    """单条引用的语义支持判定结果。"""

    citation_index: int
    verdict: str = "unknown"  # supported | partial | unsupported | unknown
    score: float = 0.0
    reason: str = ""
    verifier: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "citation_index": self.citation_index,
            "verdict": self.verdict,
            "score": round(self.score, 4),
            "reason": self.reason,
            "verifier": self.verifier,
        }


class EntailmentVerifier(ABC):
    """语义蕴含校验端口。"""

    name: str = "entailment"

    @abstractmethod
    async def verify(
        self, report: VerificationReport, collector: EvidenceCollector
    ) -> list[EntailmentVerdict]: ...


class NLIVerifier(EntailmentVerifier):
    """默认开启：用 L1 `/v1/rerank` 给「论断 → 证据原文」打支持分。"""

    name = "nli"

    def __init__(self, llm_client: Any, *, model: str, threshold: float = 0.5) -> None:
        self.llm_client = llm_client
        self.model = model
        self.threshold = threshold

    async def verify(
        self, report: VerificationReport, collector: EvidenceCollector
    ) -> list[EntailmentVerdict]:
        verdicts: list[EntailmentVerdict] = []
        for citation in report.citations:
            if not citation.verified:
                verdicts.append(
                    EntailmentVerdict(
                        citation_index=citation.citation_index,
                        verdict="unsupported",
                        reason="evidence_not_found",
                        verifier=self.name,
                    )
                )
                continue
            item = collector.get(citation.citation_index)
            claim = citation.claim_text or ""
            if item is None or not claim:
                verdicts.append(
                    EntailmentVerdict(
                        citation_index=citation.citation_index,
                        verdict="unknown",
                        reason="missing_claim_or_evidence",
                        verifier=self.name,
                    )
                )
                continue
            try:
                results = await self.llm_client.rerank(
                    claim, [item.snippet], model=self.model, top_n=1
                )
            except Exception as exc:  # noqa: BLE001 - 统一抛出由上层降级
                raise RuntimeError(f"nli_rerank_failed: {type(exc).__name__}: {exc}") from exc
            score = float(results[0].get("relevance_score", 0.0)) if results else 0.0
            if score >= self.threshold:
                verdict = "supported"
            elif score >= self.threshold * 0.6:
                verdict = "partial"
            else:
                verdict = "unsupported"
            verdicts.append(
                EntailmentVerdict(
                    citation_index=citation.citation_index,
                    verdict=verdict,
                    score=score,
                    reason=f"relevance_score={score:.4f} threshold={self.threshold}",
                    verifier=self.name,
                )
            )
        return verdicts


class LLMEntailmentVerifier(EntailmentVerifier):
    """可选增强：经 L1 chat 让模型输出结构化 verdict/reason。"""

    name = "llm"

    def __init__(self, llm_client: Any, *, model: str | None = None) -> None:
        self.llm_client = llm_client
        self.model = model

    async def verify(
        self, report: VerificationReport, collector: EvidenceCollector
    ) -> list[EntailmentVerdict]:
        verdicts: list[EntailmentVerdict] = []
        for citation in report.citations:
            item = collector.get(citation.citation_index)
            claim = citation.claim_text or ""
            if not citation.verified or item is None or not claim:
                continue
            prompt = (
                "判断下面「结论」是否被「证据原文」直接支持。只输出 JSON："
                '{"verdict":"supported|partial|unsupported","reason":"..."}\n\n'
                f"结论：{claim}\n\n证据原文：{item.snippet}\n"
            )
            try:
                result = await self.llm_client.chat(
                    [{"role": "user", "content": prompt}],
                    model=self.model,
                    temperature=0.0,
                )
                content = getattr(result, "content", "") or ""
                start, end = content.find("{"), content.rfind("}")
                payload = (
                    json.loads(content[start : end + 1])
                    if start != -1 and end > start
                    else {}
                )
            except Exception as exc:  # noqa: BLE001 - 上层统一降级
                raise RuntimeError(f"llm_entailment_failed: {type(exc).__name__}: {exc}") from exc
            verdict = str(payload.get("verdict") or "unknown")
            if verdict not in ("supported", "partial", "unsupported", "unknown"):
                verdict = "unknown"
            verdicts.append(
                EntailmentVerdict(
                    citation_index=citation.citation_index,
                    verdict=verdict,
                    reason=str(payload.get("reason") or ""),
                    verifier=self.name,
                )
            )
        return verdicts


def attach_verdicts(
    report: VerificationReport, verdicts: list[EntailmentVerdict]
) -> VerificationReport:
    """把语义判定结果**附加**到报告（只标注不删改）。"""
    by_index = {v.citation_index: v for v in verdicts}
    for citation in report.citations:
        verdict = by_index.get(citation.citation_index)
        citation.claim_supported = (
            None if verdict is None else verdict.verdict in ("supported", "partial")
        )
        if verdict is not None:
            citation.entailment = verdict.to_dict()
    return report


async def apply_entailment(
    verifier: EntailmentVerifier,
    report: VerificationReport,
    collector: EvidenceCollector,
    *,
    trace_id: str | None = None,
) -> VerificationReport:
    """执行语义校验；失败时降级为只做格式层并显式标注。"""
    try:
        verdicts = await verifier.verify(report, collector)
    except Exception as exc:  # noqa: BLE001 - 降级路径
        reason = str(exc)[:200]
        logger.warning(
            "entailment_degraded event=degrade component=entailment reason=%s "
            "fallback=format_only trace_id=%s",
            reason,
            trace_id,
        )
        report.entailment_degraded = True
        report.entailment_reason = reason
        return report
    attach_verdicts(report, verdicts)
    return report


__all__ = [
    "EntailmentVerdict",
    "EntailmentVerifier",
    "NLIVerifier",
    "LLMEntailmentVerifier",
    "attach_verdicts",
    "apply_entailment",
]
