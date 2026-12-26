"""P1.4 任务编排与 SSE 事件流测试。"""

from __future__ import annotations

import asyncio

import pytest

from app_server.clients import ServiceClients
from app_server.clients.l1_gateway import LLMResult
from app_server.config import Settings
from app_server.core.models.evidence import EvidenceItem
from app_server.core.models.task import TaskCreate
from app_server.core.orchestrator import (
    EventStream,
    InvalidTransitionError,
    ProfileResult,
    Runtime,
    TaskManager,
    assert_transition,
    can_transition,
)
from app_server.core.store import create_database
from app_server.trace import Tracer


class FakeLLM:
    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    async def aclose(self) -> None:
        return None

    async def chat(self, messages, *, model=None, temperature=None, max_tokens=None, trace_id=None):
        self.calls.append(messages)
        return LLMResult(
            content="答案 [1]",
            model=model or "fake",
            prompt_tokens=10,
            completion_tokens=5,
            cost_usd=0.0001,
            latency_ms=3,
        )


class DemoProfile:
    name = "rag"

    async def run(self, runtime: Runtime) -> ProfileResult:
        async with runtime.step("检索证据", "retrieval") as step:
            runtime.add_evidence(
                EvidenceItem(
                    id="ev_demo",
                    source_type="doc_chunk",
                    uri="docs/a.md",
                    title="a.md",
                    snippet="演示证据原文",
                    line_start=1,
                    line_end=2,
                )
            )
            step.set_output(hits=1)
        async with runtime.step("生成回答", "synthesis") as step:
            result = await runtime.llm_chat([{"role": "user", "content": "问题"}])
            cleaned, report = runtime.sanitize(result.content)
            step.set_output(content=cleaned)
        return ProfileResult(
            output_result=cleaned,
            citations=[
                {
                    "evidence_id": "ev_demo",
                    "citation_index": 1,
                    "claim_text": "答案",
                    "is_verified": report.verified,
                }
            ],
            verification=report.to_dict(),
        )


class FailingProfile:
    name = "rag"

    async def run(self, runtime: Runtime) -> ProfileResult:
        async with runtime.step("会失败的步骤", "tool"):
            raise RuntimeError("模拟下游失败")


def _build(profile=None):
    settings = Settings(
        llm_mode="mock",
        request_timeout_seconds=5.0,
        max_retries=0,
        retry_backoff_seconds=0.0,
    )
    db = create_database("sqlite+aiosqlite:///:memory:")
    return db, settings, profile


async def _prepare(profile=None):
    db, settings, _ = _build(profile)
    await db.init()
    llm = FakeLLM()
    clients = ServiceClients(llm=llm, settings=settings)
    stream = EventStream()
    tracer = Tracer("/tmp/l4_test_traces")
    manager = TaskManager(
        database=db, settings=settings, clients=clients, stream=stream, tracer=tracer
    )
    manager.register_profile("rag", profile or DemoProfile())
    return db, manager, stream, llm, tracer


def test_state_transition_matrix():
    assert can_transition("pending", "running")
    assert can_transition("running", "completed")
    assert can_transition("running", "waiting_approval")
    assert can_transition("waiting_approval", "running")
    assert can_transition("failed", "running")
    assert not can_transition("completed", "running")
    assert not can_transition("cancelled", "running")
    with pytest.raises(InvalidTransitionError):
        assert_transition("completed", "running")


def test_task_runs_to_completed_with_steps_citations_and_metrics():
    async def run():
        db, manager, stream, llm, tracer = await _prepare()
        task = await manager.create_task(TaskCreate(app_type="rag", title="演示任务"))
        assert task.status == "pending"
        final = await manager.run_task(task.id)
        assert final.status == "completed"
        assert final.output_result == "答案 [1]"
        assert final.input_tokens == 10 and final.output_tokens == 5
        assert final.total_tokens == 15
        assert final.total_cost_usd == pytest.approx(0.0001)
        assert final.latency_ms >= 0
        assert len(final.citations) == 1
        assert final.citations[0].evidence is not None
        assert final.citations[0].evidence.snippet == "演示证据原文"

        steps = await manager.get_task_steps(task.id)
        assert [s.step_name for s in steps] == ["检索证据", "生成回答"]
        assert all(s.status == "completed" for s in steps)
        assert steps[0].step_index == 0 and steps[1].step_index == 1
        assert steps[1].tokens_used == 15

        events = [e.to_dict() for e in stream.history(task.id)]
        names = [e["event"] for e in events]
        assert "task" in names and "step" in names and "evidence" in names
        assert "metrics" in names and names[-1] == "done"
        assert stream.is_closed(task.id) is True

        # Trace 事件包含任务生命周期与 LLM 事件
        trace_events = tracer.read_events(task.trace_id)
        trace_names = {e["name"] for e in trace_events}
        assert {"task_created", "task_started", "task_completed", "llm"} <= trace_names
        await db.close()

    asyncio.run(run())


def test_task_failure_marks_failed_and_closes_stream():
    async def run():
        db, manager, stream, _, tracer = await _prepare(FailingProfile())
        task = await manager.create_task(TaskCreate(app_type="rag", title="失败任务"))
        final = await manager.run_task(task.id)
        assert final.status == "failed"
        assert "模拟下游失败" in (final.error_message or "")
        steps = await manager.get_task_steps(task.id)
        assert steps[0].status == "failed"
        events = [e.to_dict() for e in stream.history(task.id)]
        assert events[-1]["event"] == "done"
        assert events[-1]["data"]["status"] == "failed"
        trace_names = {e["name"] for e in tracer.read_events(task.trace_id)}
        assert "task_failed" in trace_names
        await db.close()

    asyncio.run(run())


def test_event_stream_replay_and_live_subscription():
    async def run():
        stream = EventStream()
        stream.publish("task_x", "step", {"step_name": "a"})
        stream.publish("task_x", "step", {"step_name": "b"})

        received: list[str] = []

        async def consumer():
            async for event in stream.subscribe("task_x", replay=True):
                received.append(event.event)

        consumer_task = asyncio.create_task(consumer())
        await asyncio.sleep(0.05)
        stream.publish("task_x", "evidence", {"citation_index": 1})
        stream.close("task_x", event="done", data={"status": "completed"})
        await asyncio.wait_for(consumer_task, timeout=2)
        assert received[:2] == ["step", "step"]
        assert "evidence" in received
        assert received[-1] == "done"
        assert stream.subscriber_count("task_x") == 0
        assert len(stream.replay("task_x")) == 4

    asyncio.run(run())


def test_task_not_found_raises():
    async def run():
        db, manager, _, _, _ = await _prepare()
        from app_server.core.orchestrator import TaskNotFoundError

        with pytest.raises(TaskNotFoundError):
            await manager.get_task("task_missing")
        await db.close()

    asyncio.run(run())


def test_list_tasks_filtering_and_register_profile_guard():
    async def run():
        db, manager, _, _, _ = await _prepare()
        await manager.create_task(TaskCreate(app_type="rag", title="t1"))
        await manager.create_task(TaskCreate(app_type="coding", title="t2"))
        assert len(await manager.list_tasks()) == 2
        assert len(await manager.list_tasks(app_type="rag")) == 1
        assert len(await manager.list_tasks(status="pending")) == 2
        with pytest.raises(KeyError):
            manager.get_profile("research")
        await db.close()

    asyncio.run(run())
