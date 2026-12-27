"""证据与反幻觉系统入口。"""

from app_server.core.evidence.collector import EvidenceCollector
from app_server.core.evidence.entailment import (
    EntailmentVerdict,
    EntailmentVerifier,
    LLMEntailmentVerifier,
    NLIVerifier,
    apply_entailment,
    attach_verdicts,
)
from app_server.core.evidence.verifier import (
    CitationVerification,
    VerificationReport,
    Verifier,
)

__all__ = [
    "EvidenceCollector",
    "Verifier",
    "VerificationReport",
    "CitationVerification",
    "EntailmentVerifier",
    "EntailmentVerdict",
    "NLIVerifier",
    "LLMEntailmentVerifier",
    "attach_verdicts",
    "apply_entailment",
]
