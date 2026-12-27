"""P2.2 Deep Research Profile 测试：规划、网页解析、快照沉淀、报告与反幻觉。"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app_server.apps.research import (
    ResearchProfile,
    SubQueryPlanner,
    WebSearcher,
    extract_text_from_html,
    parse_duckduckgo_html,
)
from app_server.clients import ServiceClients
from app_server.clients.l1_gateway import LLMResult
from app_server.config import Settings
from app_server.core.models.space import SpaceCreate
from app_server.core.models.task import TaskCreate
from app_server.core.orchestrator import EventStream, TaskManager
from app_server.core.spaces import SpaceEngine
from app_server.core.store import create_database
from app_server.trace import Tracer
from tests.fakes import FakeOrchestrator


from tests.conftest import create_test_database, TEST_DATABASE_URL, TEST_SCHEMA
class ScriptedLLM:
    """按提示词标签返回脚本化内容的假 LLM。"""

    def __init__(self, *, report: str | None = None) -> None:
        self.prompts: list[str] = []
        self.report = report or "## 摘要\n核心结论一 [1]，核心结论二 [2]。\n\n## 结论与建议\n建议 [2]。"
        self.plan = '["什么是向量检索？", "混合检索有哪些方法？"]'

    async def aclose(self) -> None:
        return None

    async def chat(self, messages, *, model=None, temperature=None, max_tokens=None, trace_id=None, parent_span_id=None):
        prompt = messages[-1]["content"]
        self.prompts.append(prompt)
        if "[[PLAN_SUBQUESTIONS]]" in prompt:
            content = self.plan
        elif "[[SYNTHESIS]]" in prompt:
            content = self.report
        else:
            content = "ok"
        return LLMResult(
            content=content,
            model=model or "scripted",
            prompt_tokens=50,
            completion_tokens=80,
            cost_usd=0.0005,
            latency_ms=3,
        )


def _settings(**overrides) -> Settings:
    base = dict(
        chunk_size=200,
        chunk_overlap=20,
        retrieval_top_k=4,
        search_provider="local",
        max_retries=0,
        retry_backoff_seconds=0.0,
    )
    base.update(overrides)
    return Settings(**base)


async def _setup(*, report: str | None = None, search_provider: str = "local", transport=None):
    settings = _settings(search_provider=search_provider)
    db = create_test_database()
    await db.init()
    engine = SpaceEngine(db, settings)
    searcher = WebSearcher(engine, settings, transport=transport)
    llm = ScriptedLLM(report=report)
    clients = ServiceClients(llm=llm, settings=settings)
    stream = EventStream()
    tracer = Tracer("/tmp/l4_test_traces")
    manager = TaskManager(
        database=db, settings=settings, clients=clients, stream=stream, tracer=tracer,
        orchestrator=FakeOrchestrator(),
    )
    manager.register_profile(
        "research", ResearchProfile(space_engine=engine, settings=settings, searcher=searcher)
    )
    return db, engine, manager, stream, llm


def test_extract_text_from_html_drops_scripts_and_keeps_blocks():
    raw = """
    <html><head><title>测试页面</title><style>.x{}</style></head>
    <body><nav>导航</nav><h1>标题</h1><p>第一段正文。</p>
    <script>var a = 1;</script><p>第二段正文。</p></body></html>
    """
    title, text = extract_text_from_html(raw)
    assert title == "测试页面"
    assert "第一段正文" in text and "第二段正文" in text
    assert "var a = 1" not in text
    assert "导航" not in text


def test_extract_text_from_html_strips_nul_bytes():
    raw = "<html><head><title>页\x00面</title></head><body><p>正\x00文</p></body></html>"
    title, text = extract_text_from_html(raw)
    assert "\x00" not in title and "\x00" not in text
    assert title == "页面"
    assert "正文" in text


def test_parse_duckduckgo_html_extracts_real_urls():
    page = """
    <a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fa&amp;rut=1">示例 A</a>
    <a class="result__snippet" href="#">摘要 A</a>
    <a rel="nofollow" class="result__a" href="https://example.org/b">示例 B</a>
    """
    hits = parse_duckduckgo_html(page, max_results=4)
    assert [h.url for h in hits] == ["https://example.com/a", "https://example.org/b"]
    assert hits[0].title == "示例 A"
    assert hits[0].snippet == "摘要 A"


def test_research_profile_local_snapshot_end_to_end():
    async def run():
        db, engine, manager, stream, llm = await _setup()
        web = await engine.create_space(
            SpaceCreate(name="网页快照", space_type="web_snapshot", is_public=True)
        )
        await engine.ingest_document(
            web.id,
            uri="https://example.com/vector",
            title="向量检索介绍",
            content="向量检索使用稠密向量做语义匹配，常见索引有 HNSW。混合检索结合 BM25。",
            kind="web",
        )
        await engine.ingest_document(
            web.id,
            uri="https://example.com/hybrid",
            title="混合检索方法",
            content="混合检索把 Dense 与 BM25 的结果融合重排，常用 RRF 或加权求和。",
            kind="web",
        )
        task = await manager.create_task(
            TaskCreate(app_type="research", title="向量检索调研", input_params={"topic": "向量检索与混合检索"})
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed", final.error_message
        report = final.output_result or ""
        assert "## 摘要" in report and "## 结论与建议" in report
        assert final.citations, "应有引用"
        assert all(c.evidence is not None for c in final.citations)
        assert any("example.com" in (c.evidence.uri if c.evidence else "") for c in final.citations)
        assert final.total_tokens == 2 * 130

        steps = await manager.get_task_steps(task.id)
        step_names = [s.step_name for s in steps]
        assert "子问题分解" in step_names
        assert "证据交叉验证" in step_names
        assert "报告合成" in step_names
        # 子步骤挂在规划步骤下
        plan_step = next(s for s in steps if s.step_name == "子问题分解")
        retrieval_steps = [s for s in steps if s.step_type == "retrieval"]
        assert retrieval_steps and all(s.parent_step_id == plan_step.step_id for s in retrieval_steps)
        events = [e.event for e in stream.history(task.id)]
        assert "subquestions" in events and "evidence" in events and events[-1] == "done"
        await db.close()

    asyncio.run(run())


def test_research_profile_snapshots_web_pages_into_snapshot_space():
    async def run():
        db, engine, manager, stream, llm = await _setup()
        web = await engine.create_space(
            SpaceCreate(name="研究快照", space_type="web_snapshot")
        )
        await engine.ingest_document(
            web.id,
            uri="https://example.com/doc",
            title="文档",
            content="研究主题相关内容：向量检索与重排。",
            kind="web",
        )
        task = await manager.create_task(
            TaskCreate(
                app_type="research",
                title="沉淀快照",
                input_params={"topic": "向量检索", "snapshot_space_id": web.id},
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed", final.error_message
        stats = await engine.space_stats(web.id)
        assert stats["artifacts"] >= 1
        await db.close()

    asyncio.run(run())


def test_research_profile_with_duckduckgo_transport():
    html_page = (
        "<html><head><title>检索方法</title></head><body>"
        "<p>混合检索结合 BM25 与稠密向量，能显著提升召回。</p></body></html>"
    )
    ddg_page = (
        '<a class="result__a" href="https://example.com/retrieval">检索方法</a>'
        '<a class="result__snippet" href="#">摘要</a>'
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if "duckduckgo" in str(request.url):
            return httpx.Response(200, text=ddg_page)
        return httpx.Response(200, text=html_page)

    async def run():
        db, engine, manager, stream, llm = await _setup(
            search_provider="duckduckgo", transport=httpx.MockTransport(handler)
        )
        task = await manager.create_task(
            TaskCreate(app_type="research", title="联网调研", input_params={"topic": "混合检索"})
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed", final.error_message
        assert final.citations
        assert final.citations[0].evidence is not None
        assert final.citations[0].evidence.source_type == "web_url"
        assert final.citations[0].evidence.uri == "https://example.com/retrieval"
        assert "BM25" in final.citations[0].evidence.snippet
        await db.close()

    asyncio.run(run())


def test_research_profile_fabricated_citation_is_sanitised():
    async def run():
        report = "## 摘要\n真实结论 [1]，编造结论 [9]。\n\n## 结论与建议\n无。"
        db, engine, manager, stream, llm = await _setup(report=report)
        web = await engine.create_space(SpaceCreate(name="快照", space_type="web_snapshot"))
        await engine.ingest_document(
            web.id, uri="https://example.com/a", title="A", content="向量检索相关内容", kind="web"
        )
        task = await manager.create_task(
            TaskCreate(app_type="research", title="反幻觉", input_params={"topic": "向量检索"})
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed"
        assert "[9]" not in (final.output_result or "")
        assert "[未验证]" in (final.output_result or "")
        await db.close()

    asyncio.run(run())


def test_research_profile_no_evidence_returns_graceful_report():
    async def run():
        db, engine, manager, stream, llm = await _setup()
        task = await manager.create_task(
            TaskCreate(app_type="research", title="空证据", input_params={"topic": "没有资料的主题"})
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed"
        assert "未检索到可用的网络或知识库证据" in (final.output_result or "")
        assert final.citations == []
        await db.close()

    asyncio.run(run())
