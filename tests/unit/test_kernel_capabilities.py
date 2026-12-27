"""L4 内核新能力测试：EmbeddingProvider、SearchOptions、BudgetedContext、EntailmentVerifier 与降级显性。"""
from __future__ import annotations

import asyncio

import pytest

from app_server.clients.l1_gateway import LLMResult
from app_server.core.context_budget import (
    DEFAULT_CONTEXT_WINDOW,
    BudgetedContext,
    build_budget,
    estimate_tokens,
)
from app_server.core.evidence.collector import EvidenceCollector
from app_server.core.evidence.entailment import (
    EntailmentVerdict,
    NLIVerifier,
    apply_entailment,
    attach_verdicts,
)
from app_server.core.evidence.verifier import Verifier
from app_server.core.models.evidence import EvidenceItem
from app_server.core.spaces.embedding_provider import (
    EmbeddingError,
    HashEmbeddingProvider,
    L1EmbeddingProvider,
    build_embedding_provider,
)


# ---------------------------------------------------------------- EmbeddingProvider
class _FakeL1:
    def __init__(self, vectors=None, fail=False):
        self.vectors = vectors
        self.fail = fail
        self.calls: list[dict] = []

    async def embed(self, texts, *, model, trace_id=None, parent_span_id=None):
        self.calls.append({"texts": list(texts), "model": model})
        if self.fail:
            raise RuntimeError("l1 down")
        if self.vectors:
            return list(self.vectors[: len(texts)])
        return [[0.1, 0.2, 0.3] for _ in texts]


def test_l1_embedding_provider_batches_requests():
    async def run():
        client = _FakeL1(vectors=[[1.0, 0.0, 0.0]] * 5)
        provider = L1EmbeddingProvider(client, model="embed-1", dim=3, batch_size=2)
        vectors = await provider.embed(["a", "b", "c", "d", "e"])
        assert len(vectors) == 5
        assert [len(c["texts"]) for c in client.calls] == [2, 2, 1]
        assert client.calls[0]["model"] == "embed-1"

    asyncio.run(run())


def test_l1_embedding_provider_blocks_hash_fallback_by_default():
    async def run():
        provider = L1EmbeddingProvider(_FakeL1(fail=True), model="embed-1", dim=3)
        with pytest.raises(EmbeddingError):
            await provider.embed(["x"])
        assert provider.degraded is False

    asyncio.run(run())


def test_l1_embedding_provider_falls_back_only_when_allowed(caplog):
    async def run():
        provider = L1EmbeddingProvider(
            _FakeL1(fail=True), model="embed-1", dim=8, allow_hash_fallback=True
        )
        with caplog.at_level("WARNING"):
            vectors = await provider.embed(["hello world"])
        assert len(vectors[0]) == 8
        assert provider.degraded is True
        assert provider.degradation[0]["component"] == "embeddings"
        assert "event=degrade" in caplog.text

    asyncio.run(run())


def test_build_embedding_provider_marks_degrade_without_l1_client(caplog):
    from app_server.config import Settings

    with caplog.at_level("WARNING"):
        provider = build_embedding_provider(Settings(llm_mode="l1"))
    assert isinstance(provider, HashEmbeddingProvider)
    assert provider.degraded is True
    assert "event=degrade" in caplog.text


def test_build_embedding_provider_mock_uses_hash_silently():
    from app_server.config import Settings

    provider = build_embedding_provider(Settings(llm_mode="mock"))
    assert isinstance(provider, HashEmbeddingProvider)
    assert provider.degraded is False


# ---------------------------------------------------------------- 上下文预算
def test_budget_trim_history_respects_token_budget():
    budget = BudgetedContext(context_window=1000, output_reserve=200)
    # 最新一条很小（1 token），更早的很大（125 token）→ 只应保留最新一条
    history = [
        {"role": "user", "content": "x" * 500},
        *[{"role": "user", "content": "x" * 500} for _ in range(3)],
        {"role": "user", "content": "hi"},
    ]
    trimmed = budget.trim_history(history, budget=10)
    assert trimmed == [history[-1]]
    assert sum(budget.count(m["content"]) for m in trimmed) <= 10


def test_budget_trim_evidence_passes_char_budget():
    seen = {}
    budget = BudgetedContext(context_window=2000, output_reserve=500)

    def render(max_chars):
        seen["max_chars"] = max_chars
        return "ev" * max_chars

    text = budget.trim_evidence(render, budget=100)
    assert seen["max_chars"] >= 64
    assert text

    # 预算越小，传给 render 的字符上限越小
    budget.trim_evidence(render, budget=500)
    large = seen["max_chars"]
    budget.trim_evidence(render, budget=100)
    assert seen["max_chars"] < large


def test_budget_calibration_converges():
    budget = BudgetedContext(context_window=8192)
    baseline = budget.calibration
    budget.calibrate(estimated=100, actual=200)
    assert budget.calibration > baseline
    assert 0.25 <= budget.calibration <= 4.0


def test_build_budget_marks_degradation_when_window_missing(caplog):
    with caplog.at_level("WARNING"):
        budget = build_budget(context_window=None, max_tokens=256, settings=None)
    assert budget.context_window == DEFAULT_CONTEXT_WINDOW
    assert budget.output_reserve == 256
    assert budget.degraded[0]["component"] == "context_budget"
    assert "event=degrade" in caplog.text


def test_build_budget_prefers_l1_window_without_degradation():
    budget = build_budget(context_window=32768, max_tokens=512, settings=None)
    assert budget.context_window == 32768
    assert budget.degraded == []
    assert budget.input_budget == 32768 - 512


def test_estimate_tokens_roughly_chars_div_four():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("a" * 400) == 100


# ---------------------------------------------------------------- 语义校验
def _collector_with_evidence() -> EvidenceCollector:
    collector = EvidenceCollector()
    collector.add(
        EvidenceItem(
            id="ev_1",
            space_id="sp_1",
            artifact_id="art_1",
            chunk_id="chk_1",
            source_type="doc_chunk",
            uri="docs/refund.md",
            title="退款说明",
            line_start=1,
            line_end=2,
            snippet="用户可在购买后 7 天内申请退款。",
        )
    )
    return collector


class _FakeRerankClient:
    def __init__(self, score: float):
        self.score = score
        self.calls: list[dict] = []

    async def rerank(self, query, documents, *, model, top_n=None, trace_id=None):
        self.calls.append({"query": query, "documents": list(documents), "model": model})
        return [{"index": i, "relevance_score": self.score} for i in range(len(documents))]


def test_nli_verifier_marks_supported_claims():
    async def run():
        collector = _collector_with_evidence()
        text = "用户可以在 7 天内申请退款 [1]。"
        report = Verifier(collector).verify_citations(text, evidence_pool=collector)
        client = _FakeRerankClient(score=0.9)
        verifier = NLIVerifier(client, model="rerank-1", threshold=0.5)
        await apply_entailment(verifier, report, collector)
        assert report.citations[0].claim_supported is True
        assert report.citations[0].entailment["verdict"] == "supported"
        assert client.calls

    asyncio.run(run())


def test_nli_verifier_marks_unsupported_claims():
    async def abnormal():
        collector = _collector_with_evidence()
        text = "用户可以在 30 天内申请退款 [1]。"
        report = Verifier(collector).verify_citations(text, evidence_pool=collector)
        verifier = NLIVerifier(_FakeRerankClient(score=0.1), model="rerank-1", threshold=0.5)
        await apply_entailment(verifier, report, collector)
        assert report.citations[0].claim_supported is False
        assert report.citations[0].entailment["verdict"] == "unsupported"

    asyncio.run(abnormal())


def test_entailment_failure_degrades_to_format_only(caplog):
    async def run():
        collector = _collector_with_evidence()
        text = "用户可以在 7 天内申请退款 [1]。"
        report = Verifier(collector).verify_citations(text, evidence_pool=collector)

        class _Boom:
            async def rerank(self, *a, **kw):
                raise RuntimeError("rerank down")

        with caplog.at_level("WARNING"):
            await apply_entailment(
                NLIVerifier(_Boom(), model="rerank-1"), report, collector, trace_id="tr_x"
            )
        # 只标注不删改：格式层结果仍然有效
        assert report.verified is True
        assert report.entailment_degraded is True
        assert "rerank down" in report.entailment_reason
        assert "event=degrade" in caplog.text
        assert report.citations[0].claim_supported is None

    asyncio.run(run())


def test_attach_verdicts_does_not_mutate_verified_flag():
    collector = _collector_with_evidence()
    text = "用户可以在 7 天内申请退款 [1]。"
    report = Verifier(collector).verify_citations(text, evidence_pool=collector)
    attach_verdicts(
        report,
        [EntailmentVerdict(citation_index=1, verdict="unsupported", score=0.1, verifier="nli")],
    )
    assert report.citations[0].verified is True
    assert report.citations[0].claim_supported is False
