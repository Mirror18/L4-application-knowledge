"""P2.4 三大应用场景化端到端冒烟：Mock LLM + 本地空间，不依赖外部服务。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app_server.apps.coding import CodingProfile
from app_server.apps.rag import RagProfile
from app_server.apps.research import ResearchProfile, WebSearcher
from app_server.clients import ServiceClients, create_clients
from app_server.config import Settings
from app_server.core.models.space import SpaceCreate
from app_server.core.models.task import TaskCreate
from app_server.core.orchestrator import EventStream, TaskManager
from app_server.core.spaces import SpaceEngine
from app_server.core.store import create_database, Repositories
from app_server.trace import Tracer
from tests.fakes import ContentSandbox, FakeOrchestrator, ops_content_check

pytestmark = pytest.mark.e2e


from tests.conftest import create_test_database, TEST_DATABASE_URL, TEST_SCHEMA
def _settings(**overrides) -> Settings:
    base = dict(
        llm_mode="mock",
        search_provider="local",
        chunk_size=300,
        chunk_overlap=40,
        retrieval_top_k=5,
        max_retries=0,
        retry_backoff_seconds=0.0,
    )
    base.update(overrides)
    return Settings(**base)


async def _build_system():
    settings = _settings()
    db = create_test_database()
    await db.init()
    engine = SpaceEngine(db, settings)
    clients = create_clients(settings)
    stream = EventStream()
    tracer = Tracer("/tmp/l4_test_traces")
    manager = TaskManager(
        database=db, settings=settings, clients=clients, stream=stream, tracer=tracer,
        orchestrator=FakeOrchestrator(),
    )
    manager.register_profile("rag", RagProfile(engine, settings))
    manager.register_profile(
        "research", ResearchProfile(space_engine=engine, settings=settings)
    )
    manager.register_profile(
        "coding",
        CodingProfile(
            space_engine=engine,
            settings=settings,
            sandbox=ContentSandbox(check=ops_content_check),
        ),
    )
    return db, engine, manager, stream, clients, settings


def _make_repo(tmp_path: Path) -> Path:
    project = tmp_path / "repo"
    (project / "app").mkdir(parents=True)
    (project / "app" / "__init__.py").write_text("", encoding="utf-8")
    (project / "app" / "discount.py").write_text(
        "def apply_discount(price, rate):\n    # BUG: 折扣计算方向写反\n    return price * (1 + rate)\n",
        encoding="utf-8",
    )
    (project / "tests").mkdir()
    (project / "tests" / "test_discount.py").write_text(
        "from app.discount import apply_discount\n\n\n"
        "def test_discount():\n    assert apply_discount(100, 0.2) == 80.0\n",
        encoding="utf-8",
    )
    return project


# ------------------------------------------------------------------ RAG


def test_scenario_rag_end_to_end_with_mock_llm():
    async def run():
        db, engine, manager, stream, clients, settings = await _build_system()
        public = await engine.create_space(
            SpaceCreate(
                name="平台公共知识",
                space_type="document",
                description="平台使用手册与常见问题",
                is_public=True,
            )
        )
        private = await engine.create_space(
            SpaceCreate(
                name="租户私有知识",
                space_type="document",
                description="租户内部制度",
                tenant_id="tenant_a",
            )
        )
        await engine.ingest_document(
            public.id,
            uri="docs/faq.md",
            content="# 常见问题\n如何重置密码？在设置页面点击「重置密码」，系统会发送验证邮件。",
        )
        await engine.ingest_document(
            private.id,
            uri="docs/leave.md",
            content="# 请假制度\n员工每年享有 10 天带薪年假，需提前 3 天在 OA 提交申请。",
        )
        task = await manager.create_task(
            TaskCreate(
                app_type="rag",
                title="平台问答",
                input_params={"query": "怎么重置密码", "space_ids": [public.id]},
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed", final.error_message
        assert final.citations
        evidence = final.citations[0].evidence
        assert evidence is not None
        assert evidence.uri == "docs/faq.md"
        assert "重置密码" in evidence.snippet
        assert "[1]" in (final.output_result or "")
        # 租户隔离：只检索公共空间时不会带入私有文档
        assert all(
            (c.evidence.uri if c.evidence else "") != "docs/leave.md"
            for c in final.citations
        )
        # 用量可见
        assert final.total_tokens > 0 and final.latency_ms >= 0
        await db.close()

    asyncio.run(run())


# ------------------------------------------------------------------ Research


def test_scenario_research_end_to_end_with_web_snapshots():
    async def run():
        db, engine, manager, stream, clients, settings = await _build_system()
        web = await engine.create_space(
            SpaceCreate(name="网络快照", space_type="web_snapshot", is_public=True)
        )
        await engine.ingest_document(
            web.id,
            uri="https://example.org/rag-intro",
            title="RAG 技术综述",
            content=(
                "检索增强生成（RAG）通过外部知识检索提升大模型回答准确性。"
                "常见流程包括切片、向量化、检索与重排。"
            ),
            kind="web",
        )
        await engine.ingest_document(
            web.id,
            uri="https://example.org/hybrid-search",
            title="混合检索实践",
            content=(
                "混合检索同时使用稠密向量与 BM25 稀疏检索，常用 RRF 融合排序。"
                "在中文场景下需要专门的分词策略。"
            ),
            kind="web",
        )
        task = await manager.create_task(
            TaskCreate(
                app_type="research",
                title="RAG 技术调研",
                input_params={"topic": "检索增强生成 RAG", "max_subquestions": 3},
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed", final.error_message
        report = final.output_result or ""
        assert "## 摘要" in report and "## 结论" in report
        assert final.citations
        # 每条引用都必须对应真实证据池条目
        for citation in final.citations:
            assert citation.evidence is not None
            assert citation.evidence.uri.startswith("https://example.org/")
        steps = await manager.get_task_steps(task.id)
        assert any(s.step_type == "planning" for s in steps)
        assert sum(1 for s in steps if s.step_type == "retrieval") >= 1
        assert any(s.step_type == "verification" for s in steps)
        await db.close()

    asyncio.run(run())


# ------------------------------------------------------------------ Coding


def test_scenario_coding_end_to_end_fix_bug_and_approve(tmp_path: Path):
    project = _make_repo(tmp_path)
    source = (project / "app" / "discount.py").read_text(encoding="utf-8")

    async def run():
        db, engine, manager, stream, clients, settings = await _build_system()
        repo_space = await engine.create_space(
            SpaceCreate(name="discount-repo", space_type="code_repo")
        )
        await engine.ingest_code_file(repo_space.id, path="app/discount.py", content=source)
        task = await manager.create_task(
            TaskCreate(
                app_type="coding",
                title="修复折扣计算 bug",
                input_params={
                    "instruction": "修复 app/discount.py 中 apply_discount 折扣方向写反的问题：将 `price * (1 + rate)` 改为 `price * (1 - rate)`",
                    "space_ids": [repo_space.id],
                    "files": ["app/discount.py"],
                    "workdir": str(project),
                },
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "waiting_approval", final.error_message

        async with db.session() as session:
            patches = await Repositories(session).tasks.list_patches(task.id)
        assert len(patches) == 1
        assert patches[0].sandbox_status == "passed", patches[0].sandbox_output
        assert "1 - rate" in patches[0].modified_code_snippet
        assert patches[0].unified_diff.startswith("--- a/app/discount.py")

        approved = await manager.resolve_approval(task.id, decision="approve", comment="修复正确")
        assert approved.status == "completed"
        async with db.session() as session:
            patches_after = await Repositories(session).tasks.list_patches(task.id)
        assert patches_after[0].review_status == "approved"

        # 工作目录中的文件已被修复且测试通过
        assert "1 - rate" in (project / "app" / "discount.py").read_text(encoding="utf-8")
        await db.close()

    asyncio.run(run())


# ------------------------------------------------------------------ 证据抽查（反幻觉验收）


def test_evidence_spot_check_all_citations_traceable(tmp_path: Path):
    """验收标准：抽查引用 100% 对应真实文档/网页/代码文件行号。"""

    async def run():
        db, engine, manager, stream, clients, settings = await _build_system()
        doc_space = await engine.create_space(
            SpaceCreate(name="文档库", space_type="document", is_public=True)
        )
        await engine.ingest_document(
            doc_space.id,
            uri="docs/policy.md",
            content="# 售后政策\n商品签收后 7 天内可无理由退货。\n退款 3 个工作日到账。",
        )
        task = await manager.create_task(
            TaskCreate(
                app_type="rag",
                title="售后问答",
                input_params={"query": "退货期限是多久", "space_ids": [doc_space.id]},
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed"
        assert final.citations

        # 逐条抽查：证据必须能在数据库中查到，且原文与库内切片一致
        async with db.session() as session:
            repos = Repositories(session)
            for citation in final.citations:
                stored = await repos.evidences.get(citation.evidence_id)
                assert stored is not None, f"引用 {citation.citation_index} 无对应证据"
                assert stored.snippet == (citation.evidence.snippet if citation.evidence else "")
                assert stored.uri == (citation.evidence.uri if citation.evidence else "")
                # 证据原文确实存在于其所属切片中
                if stored.chunk_id:
                    chunks = await repos.artifacts.list_chunks(stored.space_id or "")
                    matched = [c for c in chunks if c.id == stored.chunk_id]
                    assert matched and stored.snippet == matched[0].content
        await db.close()

    asyncio.run(run())


def test_all_three_profiles_registered_and_unknown_rejected():
    async def run():
        db, engine, manager, stream, clients, settings = await _build_system()
        for app_type in ("rag", "research", "coding"):
            assert manager.get_profile(app_type).name == app_type
        with pytest.raises(KeyError):
            manager.get_profile("unknown")
        await db.close()

    asyncio.run(run())
