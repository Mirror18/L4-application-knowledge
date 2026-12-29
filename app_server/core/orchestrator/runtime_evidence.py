"""Runtime 证据池操作与反幻觉校验（格式层 + NLI 语义层）。"""

from __future__ import annotations

import logging
from typing import Any

from app_server.core.evidence import NLIVerifier, VerificationReport
from app_server.core.evidence.entailment import apply_entailment
from app_server.core.models.evidence import EvidenceItem

logger = logging.getLogger(__name__)


class RuntimeEvidenceMixin:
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
                logger.warning(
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
