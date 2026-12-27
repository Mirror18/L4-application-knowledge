"""P2.1 Multi-Space RAG Profile 测试：路由、混检、引用、反幻觉。"""

from __future__ import annotations

import asyncio

from app_server.apps.rag import RagProfile, route_spaces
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
    """按提示词内容返回脚本化答案的假 LLM。"""

    def __init__(self, answer_builder=None) -> None:
        self.answer_builder = answer_builder or (lambda prompt: "答案 [1]")
        self.prompts: list[str] = []

    async def aclose(self) -> None:
        return None

    async def chat(self, messages, *, model=None, temperature=None, max_tokens=None, trace_id=None, parent_span_id=None):
        prompt = messages[-1]["content"]
        self.prompts.append(prompt)
        content = self.answer_builder(prompt)
        return LLMResult(
            content=content,
            model=model or "scripted",
            prompt_tokens=20,
            completion_tokens=10,
            cost_usd=0.0002,
            latency_ms=2,
        )


def _settings(**overrides) -> Settings:
    base = dict(
        chunk_size=200,
        chunk_overlap=30,
        retrieval_top_k=4,
        max_retries=0,
        retry_backoff_seconds=0.0,
    )
    base.update(overrides)
    return Settings(**base)


async def _setup(answer_builder=None):
    settings = _settings()
    db = create_test_database()
    await db.init()
    engine = SpaceEngine(db, settings)
    llm = ScriptedLLM(answer_builder)
    clients = ServiceClients(llm=llm, settings=settings)
    stream = EventStream()
    tracer = Tracer("/tmp/l4_test_traces")
    manager = TaskManager(
        database=db, settings=settings, clients=clients, stream=stream, tracer=tracer,
        orchestrator=FakeOrchestrator(),
    )
    manager.register_profile("rag", RagProfile(engine, settings))
    return db, engine, manager, stream, llm


def test_route_spaces_prefers_matching_description():
    from app_server.core.models.space import SpaceRead
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    spaces = [
        SpaceRead(
            id="sp_doc",
            name="产品文档库",
            space_type="document",
            description="包含退款、发票、售后等客服文档",
            tenant_id="t1",
            is_public=True,
            config={},
            created_at=now,
            updated_at=now,
        ),
        SpaceRead(
            id="sp_code",
            name="后端代码仓库",
            space_type="code_repo",
            description="Python 后端服务源码与部署脚本",
            tenant_id="t1",
            is_public=True,
            config={},
            created_at=now,
            updated_at=now,
        ),
    ]
    routed = route_spaces("用户如何申请退款", spaces, dim=64)
    assert routed[0].space.id == "sp_doc"
    assert routed[0].score >= routed[1].score


def test_rag_profile_end_to_end_with_citation_and_verification():
    async def run():
        db, engine, manager, stream, llm = await _setup(
            lambda prompt: "退款需在 7 天内申请 [1]，3 个工作日内到账 [1]。"
        )
        space = await engine.create_space(
            SpaceCreate(name="客服文档", space_type="document", description="退款与售后", is_public=True)
        )
        await engine.ingest_document(
            space.id,
            uri="docs/refund.md",
            content="# 退款政策\n用户在下单后 7 天内可以申请无理由退款。\n退款将在 3 个工作日内原路返回。",
        )
        await engine.ingest_document(
            space.id,
            uri="docs/shipping.md",
            content="# 发货说明\n订单一般在 24 小时内发货。",
        )

        task = await manager.create_task(
            TaskCreate(
                app_type="rag",
                title="退款咨询",
                input_params={"query": "退款多久到账", "space_ids": [space.id]},
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed", final.error_message
        assert "退款" in (final.output_result or "")
        assert final.citations, "应产生引用明细"
        assert final.citations[0].evidence is not None
        assert final.citations[0].evidence.uri == "docs/refund.md"
        assert final.citations[0].is_verified is True
        assert final.total_tokens == 30

        steps = await manager.get_task_steps(task.id)
        assert [s.step_type for s in steps] == [
            "routing",
            "retrieval",
            "synthesis",
            "verification",
        ]
        assert all(s.status == "completed" for s in steps)

        events = [e.event for e in stream.history(task.id)]
        assert "spaces" in events and "evidence" in events and "metrics" in events
        assert events[-1] == "done"

        # 证据池内容与提示词证据段格式
        assert any("[1] (docs/refund.md)" in p for p in llm.prompts)
        await db.close()

    asyncio.run(run())


def test_rag_profile_flags_fabricated_citation():
    async def run():
        db, engine, manager, stream, llm = await _setup(
            lambda prompt: "退款 7 天 [1]，另外编造了一个来源 [7]。"
        )
        space = await engine.create_space(SpaceCreate(name="客服文档", space_type="document"))
        await engine.ingest_document(
            space.id,
            uri="docs/refund.md",
            content="用户在下单后 7 天内可以申请无理由退款。",
        )
        task = await manager.create_task(
            TaskCreate(
                app_type="rag",
                title="反幻觉验证",
                input_params={"query": "退款政策", "space_ids": [space.id]},
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed"
        assert "[7]" not in (final.output_result or "")
        assert "[未验证]" in (final.output_result or "")
        verified_flags = {c.citation_index: c.is_verified for c in final.citations}
        assert verified_flags.get(1) is True
        await db.close()

    asyncio.run(run())


def test_rag_profile_handles_no_evidence_gracefully():
    async def run():
        db, engine, manager, stream, llm = await _setup()
        space = await engine.create_space(SpaceCreate(name="空空间", space_type="document"))
        task = await manager.create_task(
            TaskCreate(
                app_type="rag",
                title="无证据",
                input_params={"query": "完全不相关的问题", "space_ids": [space.id]},
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed"
        assert "未找到相关依据" in (final.output_result or "")
        assert final.citations == []
        assert llm.prompts == []  # 没有证据时不调用 LLM
        await db.close()

    asyncio.run(run())


def test_rag_profile_auto_routes_when_space_ids_omitted():
    async def run():
        db, engine, manager, stream, llm = await _setup(
            lambda prompt: "答案见 [1]。"
        )
        sp_doc = await engine.create_space(
            SpaceCreate(name="产品文档", space_type="document", description="退款 售后 客服", is_public=True)
        )
        sp_code = await engine.create_space(
            SpaceCreate(name="代码仓库", space_type="code_repo", description="后端 Python 源码", is_public=True)
        )
        await engine.ingest_document(sp_doc.id, uri="docs/refund.md", content="退款政策：7 天内可申请退款。")
        await engine.ingest_code_file(sp_code.id, path="app.py", content="def refund():\n    return True\n")
        task = await manager.create_task(
            TaskCreate(
                app_type="rag",
                title="自动路由",
                input_params={"query": "退款怎么申请"},
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed"
        steps = await manager.get_task_steps(task.id)
        selected = steps[0].output_payload["selected_spaces"]
        assert any(s["id"] == sp_doc.id for s in selected)
        await db.close()

    asyncio.run(run())
