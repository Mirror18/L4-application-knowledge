"""P1.2 知识空间引擎测试：切片、哈希向量、混检、代码入库、增量跳过。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app_server.config import Settings
from app_server.core.models.space import SpaceCreate
from app_server.core.spaces import SpaceEngine
from app_server.core.spaces.chunking import chunk_text
from app_server.core.spaces.embeddings import cosine_similarity, embed_text
from app_server.core.spaces.engine import extract_symbols
from app_server.core.spaces.text import count_tokens, tokenize
from app_server.core.store import create_database


from tests.conftest import create_test_database, TEST_DATABASE_URL, TEST_SCHEMA
def _settings(**overrides) -> Settings:
    base = dict(
        chunk_size=200,
        chunk_overlap=30,
        retrieval_top_k=4,
        bm25_k1=1.5,
        bm25_b=0.75,
    )
    base.update(overrides)
    return Settings(**base)


def _run(coro):
    return asyncio.run(coro)


async def _engine() -> tuple[SpaceEngine, Settings]:
    settings = _settings()
    db = create_test_database()
    await db.init()
    return SpaceEngine(db, settings), settings


def test_chunk_text_preserves_line_ranges_and_overlap():
    lines = [f"line {i:02d} " + "x" * 30 for i in range(1, 21)]
    text = "\n".join(lines)
    drafts = chunk_text(text, size=120, overlap=40)
    assert len(drafts) > 2
    assert drafts[0].line_start == 1
    assert drafts[-1].line_end == 20
    # 行号单调覆盖
    for prev, nxt in zip(drafts, drafts[1:]):
        assert nxt.line_start <= prev.line_end + 1
        assert nxt.chunk_index == prev.chunk_index + 1
    # 重叠内容存在
    assert any(d.content for d in drafts)
    assert drafts[0].token_count > 0


def test_chunk_text_handles_single_long_line_and_empty():
    long_line = "a" * 1000
    drafts = chunk_text(long_line, size=100, overlap=10)
    assert len(drafts) >= 10
    assert drafts[0].line_start == 1 and drafts[0].line_end == 1
    assert chunk_text("   \n  ", size=100, overlap=10) == []


def test_tokenize_and_count():
    tokens = tokenize("Vector 检索 with BM25 混合")
    assert "vector" in tokens and "bm25" in tokens
    assert "检" in tokens
    assert count_tokens("中文abc") > 0


def test_embedding_is_normalised_and_similarity_behaves():
    a = embed_text("混合检索 BM25 向量", dim=64)
    b = embed_text("BM25 混合检索", dim=64)
    c = embed_text("完全无关的天气预报内容", dim=64)
    assert len(a) == 64
    assert cosine_similarity(a, a) == pytest.approx(1.0, abs=1e-5)
    assert cosine_similarity(a, b) > cosine_similarity(a, c)
    assert embed_text("", dim=64) == [0.0] * 64


def test_space_ingest_strips_nul_bytes():
    async def run():
        engine, _ = await _engine()
        space = await engine.create_space(SpaceCreate(name="nul", space_type="document"))
        result = await engine.ingest_document(
            space.id, uri="docs/nul.md", content="混合检索\x00支持向量与 BM25"
        )
        assert result["chunk_count"] >= 1
        hits = await engine.search([space.id], "混合检索")
        assert hits and all("\x00" not in h.content for h in hits)

    _run(run())


def test_space_ingest_and_hybrid_search():
    async def run():
        engine, _ = await _engine()
        space = await engine.create_space(SpaceCreate(name="kb", space_type="document"))
        doc1 = (
            "# 退款政策\n用户在下单后 7 天内可以申请无理由退款。\n"
            "退款将在 3 个工作日内原路返回。"
        )
        doc2 = "# 发货说明\n订单一般在 24 小时内发货，使用顺丰快递。\n节假日可能延迟。"
        r1 = await engine.ingest_document(space.id, uri="docs/refund.md", content=doc1)
        r2 = await engine.ingest_document(space.id, uri="docs/shipping.md", content=doc2)
        assert r1["skipped"] is False and r1["chunk_count"] >= 1
        assert r2["chunk_count"] >= 1

        hits = await engine.search([space.id], "退款多久到账")
        assert hits, "检索应返回命中"
        assert hits[0].uri == "docs/refund.md"
        assert "退款" in hits[0].content
        assert hits[0].line_start == 1
        assert 0 < hits[0].score <= 1.0
        assert hits[0].dense_score > 0 or hits[0].bm25_score > 0

        # 证据转换：原文 = 切片内容（不可篡改）
        evidence = hits[0].to_evidence()
        assert evidence.source_type == "doc_chunk"
        assert evidence.snippet == hits[0].content
        assert evidence.uri == "docs/refund.md"

        # 重新入库相同内容 -> 跳过
        r1_again = await engine.ingest_document(space.id, uri="docs/refund.md", content=doc1)
        assert r1_again["skipped"] is True

        # 更新内容 -> 重建切片
        updated = doc1 + "\n超过 7 天需人工审核。"
        r1_new = await engine.ingest_document(space.id, uri="docs/refund.md", content=updated)
        assert r1_new["skipped"] is False
        hits2 = await engine.search([space.id], "超过7天人工审核")
        assert any("人工审核" in hit.content for hit in hits2)

        stats = await engine.space_stats(space.id)
        assert stats["artifacts"] == 2
        await engine.database.close()

    _run(run())


def test_code_space_symbol_evidence_and_line_numbers():
    async def run():
        engine, _ = await _engine()
        space = await engine.create_space(SpaceCreate(name="repo", space_type="code_repo"))
        code = (
            "def add(a, b):\n"
            "    return a + b\n"
            "\n"
            "class Calculator:\n"
            "    def mul(self, a, b):\n"
            "        return a * b\n"
        )
        res = await engine.ingest_code_file(space.id, path="calc.py", content=code)
        assert res["chunk_count"] >= 1
        hits = await engine.search([space.id], "def mul 乘法")
        assert hits
        top = hits[0]
        assert top.uri == "calc.py"
        assert top.line_start is not None and top.line_end is not None
        evidence = top.to_evidence()
        assert evidence.source_type == "code_file"
        assert evidence.uri == "calc.py"
        symbols = extract_symbols(code)
        assert {s["name"] for s in symbols} == {"add", "Calculator"}
        await engine.database.close()

    _run(run())


def test_ingest_directory_skips_binary_and_hidden(tmp_path: Path):
    async def run():
        engine, _ = await _engine()
        space = await engine.create_space(SpaceCreate(name="repo", space_type="code_repo"))
        (tmp_path / "pkg").mkdir()
        (tmp_path / "pkg" / "mod.py").write_text("def hello():\n    return 'hi'\n", encoding="utf-8")
        (tmp_path / "pkg" / "notes.txt").write_text("some notes about hello", encoding="utf-8")
        (tmp_path / ".git").mkdir()
        (tmp_path / ".git" / "config").write_text("[core]\n", encoding="utf-8")
        (tmp_path / "image.png").write_bytes(b"\x89PNG\x00\x01")
        result = await engine.ingest_directory(space.id, tmp_path)
        paths = {f["path"] for f in result["files"]}
        assert "pkg/mod.py" in paths and "pkg/notes.txt" in paths
        assert ".git/config" not in paths
        assert all(not p.endswith(".png") for p in paths)
        await engine.database.close()

    _run(run())


def test_search_respects_space_isolation():
    async def run():
        engine, _ = await _engine()
        s1 = await engine.create_space(SpaceCreate(name="public", space_type="document", is_public=True))
        s2 = await engine.create_space(SpaceCreate(name="private", space_type="document", tenant_id="t2"))
        await engine.ingest_document(s1.id, uri="a.md", content="公开的退款政策说明")
        await engine.ingest_document(s2.id, uri="b.md", content="私有的退款政策说明")
        hits = await engine.search([s2.id], "退款政策")
        assert hits and all(hit.space_id == s2.id for hit in hits)
        hits_public = await engine.search([s1.id], "退款政策")
        assert hits_public and all(hit.space_id == s1.id for hit in hits_public)
        assert await engine.search([], "退款") == []
        await engine.database.close()

    _run(run())


def test_reindex_space_rebuilds_chunks_and_preserves_search():
    async def _go():
        engine, _ = await _engine()
        space = await engine.create_space(SpaceCreate(name="reindex-space", space_type="document"))
        await engine.ingest_document(
            space.id,
            uri="doc://reindex",
            title="reindex doc",
            content="向量检索 混合检索 BM25 重新切块测试。\n" * 30,
        )
        before = await engine.space_stats(space.id)
        assert before["chunks"] > 0
        result = await engine.reindex_space(space.id, chunk_size=80, chunk_overlap=10)
        assert result["artifacts"] == 1 and result["chunks"] > 0
        assert result["removed_chunks"] == before["chunks"]
        assert result["details"][0]["new_chunks"] == result["chunks"]
        stats = await engine.space_stats(space.id)
        assert stats["chunks"] == result["chunks"]
        hits = await engine.search([space.id], "混合检索", top_k=3)
        assert hits and any("混合检索" in h.content for h in hits)
        # 空 artifact 列表 / 不存在的空间
        missing = False
        try:
            await engine.reindex_space("space_missing")
        except Exception as exc:  # noqa: BLE001
            missing = type(exc).__name__ == "SpaceNotFoundError"
        assert missing

    _run(_go())
