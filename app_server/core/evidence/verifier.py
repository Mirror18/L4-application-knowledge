"""反幻觉校验器：核验报告/回答中的 `[n]` 角标是否都有证据池背书。

规则（对应 CONVENTIONS.md §4）：
1. 文本中出现的每个 `[n]` 必须能在证据池找到序号为 n 的证据，否则标为 unverified；
2. 对代码类证据（`source_type == "code_file"`），若文本以 `path:line_start-line_end`
   形式引用，则行号范围必须落在该证据真实行号内，否则标为 unverified；
3. 证据池中存在但未被引用的证据不视作错误，只记录 unused；
4. 校验器不修改证据原文，只产出结构化校验结果与一个安全的文本副本。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app_server.core.evidence.collector import EvidenceCollector
from app_server.core.models.evidence import EvidenceItem

_CITATION_RE = re.compile(r"\[(\d{1,3})\]")
_CODE_RANGE_RE = re.compile(
    r"([A-Za-z0-9_./\-]+\.[A-Za-z0-9_]+):(\d+)(?:\s*[-–~]\s*(\d+))?"
)


@dataclass
class CitationVerification:
    """单条引用校验结果。"""

    citation_index: int
    evidence_id: str | None
    verified: bool
    reason: str = ""
    claim_text: str | None = None
    evidence: dict[str, Any] | None = None
    # 语义层结果（可选）：是否被证据支持；None 表示未做语义校验
    claim_supported: bool | None = None
    entailment: dict[str, Any] | None = None


@dataclass
class VerificationReport:
    """整篇文本的校验报告。"""

    verified: bool
    citations: list[CitationVerification] = field(default_factory=list)
    unverified_indices: list[int] = field(default_factory=list)
    unused_indices: list[int] = field(default_factory=list)
    invalid_code_refs: list[dict[str, Any]] = field(default_factory=list)
    # 语义校验降级标记（True 表示本次只做了格式层）
    entailment_degraded: bool = False
    entailment_reason: str = ""

    @property
    def verified_citations(self) -> list[CitationVerification]:
        return [c for c in self.citations if c.verified]

    @property
    def unverified_citations(self) -> list[CitationVerification]:
        return [c for c in self.citations if not c.verified]

    def to_dict(self) -> dict[str, Any]:
        return {
            "verified": self.verified,
            "citations": [
                {
                    "citation_index": c.citation_index,
                    "evidence_id": c.evidence_id,
                    "verified": c.verified,
                    "reason": c.reason,
                    "claim_text": c.claim_text,
                    "claim_supported": c.claim_supported,
                    "entailment": c.entailment,
                }
                for c in self.citations
            ],
            "unverified_indices": self.unverified_indices,
            "unused_indices": self.unused_indices,
            "invalid_code_refs": self.invalid_code_refs,
            "entailment_degraded": self.entailment_degraded,
            "entailment_reason": self.entailment_reason,
        }


class Verifier:
    """引用校验器。"""

    def __init__(self, collector: EvidenceCollector | None = None) -> None:
        self.collector = collector or EvidenceCollector()

    # ------------------------------------------------------------------ 辅助

    @staticmethod
    def _claim_for(text: str, index: int) -> str | None:
        """取 `[n]` 所在句作为论断文本（截断到 200 字符）。

        先按行切分，再取包含 `[index]` 的行；避免把 URI 中的 `.` 误判为句末。
        """
        for line in (text or "").splitlines():
            if f"[{index}]" not in line:
                continue
            # 去掉行内可能存在的其他引用角标后再截断
            stripped = line.strip()
            if len(stripped) > 200:
                position = stripped.find(f"[{index}]")
                start = max(0, position - 120)
                stripped = stripped[start : start + 200]
            return stripped or None
        return None

    @staticmethod
    def _evidence_dict(item: EvidenceItem) -> dict[str, Any]:
        return {
            "id": item.id,
            "source_type": item.source_type,
            "uri": item.uri,
            "title": item.title,
            "line_start": item.line_start,
            "line_end": item.line_end,
            "snippet": item.snippet,
        }

    def _check_code_refs(self, text: str) -> list[dict[str, Any]]:
        """校验 `path:line_start-line_end` 形式的代码行号引用。"""
        invalid: list[dict[str, Any]] = []
        evidences = self.collector.all()
        for match in _CODE_RANGE_RE.finditer(text):
            path = match.group(1)
            line_start = int(match.group(2))
            line_end = int(match.group(3) or match.group(2))
            candidates = [
                ev for ev in evidences
                if ev.source_type == "code_file" and (ev.uri == path or ev.uri.endswith(path))
            ]
            if not candidates:
                continue  # 纯文本提及文件路径，不视为引用错误
            ok = False
            for ev in candidates:
                ev_start = ev.line_start or 1
                ev_end = ev.line_end or ev_start
                if ev_start <= line_start and line_end <= ev_end:
                    ok = True
                    break
            if not ok:
                invalid.append(
                    {
                        "file_path": path,
                        "line_start": line_start,
                        "line_end": line_end,
                        "reason": "line_range_out_of_evidence",
                    }
                )
        return invalid

    # ------------------------------------------------------------------ 主入口

    def verify_citations(
        self,
        text: str,
        *,
        evidence_pool: EvidenceCollector | None = None,
    ) -> VerificationReport:
        """二阶校验文本中的所有引用，返回结构化报告。"""
        collector = evidence_pool or self.collector
        indices = [int(m.group(1)) for m in _CITATION_RE.finditer(text or "")]
        unique_indices = sorted(set(indices))
        citations: list[CitationVerification] = []
        unverified: list[int] = []

        for index in unique_indices:
            item = collector.get(index)
            claim = self._claim_for(text, index)
            if item is None:
                unverified.append(index)
                citations.append(
                    CitationVerification(
                        citation_index=index,
                        evidence_id=None,
                        verified=False,
                        reason="evidence_not_found",
                        claim_text=claim,
                    )
                )
                continue
            citations.append(
                CitationVerification(
                    citation_index=index,
                    evidence_id=item.id,
                    verified=True,
                    claim_text=claim,
                    evidence=self._evidence_dict(item),
                )
            )

        invalid_code_refs = self._check_code_refs(text or "")
        used = set(unique_indices)
        unused = sorted(i for i in collector.by_index() if i not in used)
        report = VerificationReport(
            verified=not unverified and not invalid_code_refs,
            citations=citations,
            unverified_indices=unverified,
            unused_indices=unused,
            invalid_code_refs=invalid_code_refs,
        )
        return report

    def sanitize(
        self,
        text: str,
        *,
        evidence_pool: EvidenceCollector | None = None,
        placeholder: str = "[未验证]",
    ) -> tuple[str, VerificationReport]:
        """返回剔除未验证引用后的安全文本（`[99]` → `[未验证]`）。"""
        collector = evidence_pool or self.collector
        report = self.verify_citations(text, evidence_pool=collector)

        def _replace(match: re.Match[str]) -> str:
            index = int(match.group(1))
            if collector.get(index) is None:
                return placeholder
            return match.group(0)

        cleaned = _CITATION_RE.sub(_replace, text or "")
        return cleaned, report


__all__ = ["Verifier", "VerificationReport", "CitationVerification"]
