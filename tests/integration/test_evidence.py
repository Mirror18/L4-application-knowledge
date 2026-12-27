"""P1.3 证据池与反幻觉校验器测试。"""

from __future__ import annotations

import asyncio

import pytest

from app_server.config import Settings
from app_server.core.evidence import EvidenceCollector, Verifier
from app_server.core.models.evidence import EvidenceItem
from app_server.core.models.space import SpaceCreate
from app_server.core.spaces import SpaceEngine
from app_server.core.store import create_database


from tests.conftest import create_test_database, TEST_DATABASE_URL, TEST_SCHEMA
def _item(idx: int, **overrides) -> EvidenceItem:
    base = dict(
        id=f"ev_{idx}",
        source_type="doc_chunk",
        uri=f"docs/doc{idx}.md",
        title=f"doc{idx}.md",
        snippet=f"第 {idx} 条证据原文",
        line_start=1,
        line_end=5,
    )
    base.update(overrides)
    return EvidenceItem(**base)


def test_collector_assigns_stable_indices_and_does_not_overwrite():
    collector = EvidenceCollector()
    first = collector.add(_item(1))
    second = collector.add(_item(2))
    assert collector.get(1) is first
    assert collector.get(2) is second
    assert collector.index_of("ev_2") == 2
    assert len(collector) == 2
    # 重复 ID 不覆盖原文
    dup = collector.add(_item(1, snippet="被篡改的原文"))
    assert dup.snippet == "第 1 条证据原文"
    assert collector.get(1).snippet == "第 1 条证据原文"
    # 显式编号
    third = collector.add(_item(3), citation_index=10)
    assert collector.get(10) is third


def test_collector_render_context_format():
    collector = EvidenceCollector()
    collector.add(_item(1))
    collector.add(_item(2, snippet="多行\n证据\n内容"))
    rendered = collector.render_context()
    lines = rendered.splitlines()
    assert lines[0].startswith("[1] (docs/doc1.md) ")
    assert lines[1].startswith("[2] (docs/doc2.md) ")
    assert "\n" not in lines[1]


def test_verifier_flags_fabricated_citation():
    collector = EvidenceCollector()
    collector.add(_item(1))
    verifier = Verifier(collector)
    report = verifier.verify_citations("真实结论 [1]，编造结论 [9]。")
    assert report.verified is False
    assert report.unverified_indices == [9]
    assert len(report.verified_citations) == 1
    assert report.citations[0].evidence_id == "ev_1"
    assert "真实结论" in (report.citations[0].claim_text or "")


def test_verifier_accepts_all_valid_citations_and_reports_unused():
    collector = EvidenceCollector()
    collector.add(_item(1))
    collector.add(_item(2))
    collector.add(_item(3))
    verifier = Verifier(collector)
    report = verifier.verify_citations("结论 A [1]，结论 B [2]。")
    assert report.verified is True
    assert report.unverified_indices == []
    assert report.unused_indices == [3]


def test_verifier_checks_code_line_range():
    collector = EvidenceCollector()
    collector.add(
        _item(
            1,
            source_type="code_file",
            uri="src/app.py",
            title="app.py",
            snippet="def add(a, b):\n    return a + b",
            line_start=10,
            line_end=11,
        )
    )
    verifier = Verifier(collector)
    ok = verifier.verify_citations("见 src/app.py:10-11 [1]")
    assert ok.verified is True
    assert ok.invalid_code_refs == []
    bad = verifier.verify_citations("见 src/app.py:50-60 [1]")
    assert bad.verified is False
    assert bad.invalid_code_refs[0]["reason"] == "line_range_out_of_evidence"
    # 未提及代码行号的文本不受影响
    plain = verifier.verify_citations("见 src/app.py [1]")
    assert plain.verified is True


def test_verifier_sanitize_replaces_unverified_placeholder():
    collector = EvidenceCollector()
    collector.add(_item(1))
    verifier = Verifier(collector)
    cleaned, report = verifier.sanitize("有效 [1] 与伪造 [7]")
    assert "[1]" in cleaned
    assert "[7]" not in cleaned
    assert "[未验证]" in cleaned
    assert report.unverified_indices == [7]


def test_collector_persist_and_read_back():
    async def run():
        settings = Settings()
        db = create_test_database()
        await db.init()
        engine = SpaceEngine(db, settings)
        space = await engine.create_space(SpaceCreate(name="kb", space_type="document"))
        collector = EvidenceCollector(database=db)
        collector.add(_item(1, space_id=space.id))
        collector.add(_item(2, space_id=space.id))
        written = await collector.persist()
        assert written == 2
        # 二次 persist 不重复写
        assert await collector.persist() == 0
        from app_server.core.store import Repositories

        async with db.session() as session:
            stored = await Repositories(session).evidences.list_by_ids(["ev_1", "ev_2"])
        assert {item.id for item in stored} == {"ev_1", "ev_2"}
        await db.close()

    asyncio.run(run())


def test_verifier_with_no_citations_returns_verified_true():
    report = Verifier().verify_citations("没有任何引用的普通文本。")
    assert report.verified is True
    assert report.citations == []
