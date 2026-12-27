"""Phase 0 工程化与下层客户端测试：配置、客户端重试/透传、Trace 契约。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app_server.clients import create_clients
from app_server.clients.base import GatewayUnavailableError, RemoteServiceError
from app_server.clients.l1_gateway import LLMResult
from app_server.config import Settings, load_settings
from app_server.trace import Tracer, new_trace_id, normalize_kind


def _mock_settings(**overrides) -> Settings:
    base = dict(
        gateway_url="http://l1.test/v1",
        gateway_key="sk-test",
        agent_url="http://l2.test",
        workflow_url="http://l3.test",
        request_timeout_seconds=5.0,
        max_retries=2,
        retry_backoff_seconds=0.0,
        llm_mode="l1",
    )
    base.update(overrides)
    return Settings(**base)


def test_load_settings_reads_env(monkeypatch):
    monkeypatch.setenv("AICODING_GATEWAY_URL", "http://127.0.0.1:9999/v1/")
    monkeypatch.setenv("AICODING_GATEWAY_KEY", "sk-env")
    monkeypatch.setenv("AICODING_LLM_MODE", "mock")
    monkeypatch.setenv("AICODING_RETRIEVAL_TOP_K", "3")
    s = load_settings()
    assert s.gateway_url == "http://127.0.0.1:9999/v1"
    assert s.gateway_key == "sk-env"
    assert s.llm_mode == "mock"
    assert s.retrieval_top_k == 3


def test_client_retries_idempotent_get_on_5xx_then_succeeds():
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("X-Trace-Id") == "tr_abc"
        assert request.method == "GET"
        attempts["count"] += 1
        if attempts["count"] < 3:
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(200, json={"data": [{"id": "qwen3-0.6b"}]})

    settings = _mock_settings()
    clients = create_clients(settings, transports={"l1": httpx.MockTransport(handler)})

    async def run():
        try:
            return await clients.llm.models(trace_id="tr_abc")
        finally:
            await clients.aclose()

    models = asyncio.run(run())
    assert models == ["qwen3-0.6b"]
    assert attempts["count"] == 3


def test_llm_chat_post_is_not_retried_to_avoid_double_billing():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(503, json={"error": "busy"})

    settings = _mock_settings(max_retries=3)
    clients = create_clients(settings, transports={"l1": httpx.MockTransport(handler)})

    async def run():
        try:
            await clients.llm.chat([{"role": "user", "content": "hi"}])
        finally:
            await clients.aclose()

    with pytest.raises(RemoteServiceError):
        asyncio.run(run())
    assert calls["count"] == 1


def test_llm_chat_uses_cost_from_l1_header_and_falls_back_locally():
    payload = {
        "model": "qwen3-0.6b",
        "choices": [{"message": {"content": "hello"}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }
    responses = [
        httpx.Response(200, json=payload, headers={"X-Cost-Usd": "0.12345678"}),
        httpx.Response(200, json=payload),
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return responses.pop(0)

    settings = _mock_settings(price_input_per_1m_usd=1.0, price_output_per_1m_usd=2.0)
    clients = create_clients(settings, transports={"l1": httpx.MockTransport(handler)})

    async def run():
        try:
            first = await clients.llm.chat([{"role": "user", "content": "hi"}])
            second = await clients.llm.chat([{"role": "user", "content": "hi"}])
            return first, second
        finally:
            await clients.aclose()

    first, second = asyncio.run(run())
    assert first.cost_usd == pytest.approx(0.12345678)
    assert second.cost_usd == pytest.approx((10 * 1.0 + 5 * 2.0) / 1_000_000)


def test_client_raises_gateway_unavailable_after_exhausting_retries():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    settings = _mock_settings()
    clients = create_clients(settings, transports={"l1": httpx.MockTransport(handler)})

    async def run():
        try:
            await clients.llm.chat([{"role": "user", "content": "hi"}])
        finally:
            await clients.aclose()

    with pytest.raises(GatewayUnavailableError):
        asyncio.run(run())


def test_client_does_not_retry_on_4xx():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(401, json={"error": "bad key"})

    settings = _mock_settings()
    clients = create_clients(settings, transports={"l1": httpx.MockTransport(handler)})

    async def run():
        try:
            await clients.llm.chat([{"role": "user", "content": "hi"}])
        finally:
            await clients.aclose()

    with pytest.raises(RemoteServiceError) as exc:
        asyncio.run(run())
    assert exc.value.status_code == 401
    assert calls["count"] == 1


def test_l2_and_l3_clients_send_contract_payloads():
    seen: list[httpx.Request] = []

    def l2_handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"run_id": "run_1", "status": "ok"})

    def l3_handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"run_id": "wf_1", "status": "RUNNING"})

    settings = _mock_settings()
    clients = create_clients(
        settings,
        transports={
            "l2": httpx.MockTransport(l2_handler),
            "l3": httpx.MockTransport(l3_handler),
        },
    )

    async def run():
        await clients.l2.run_task("查一下天气", trace_id="tr_t1")
        await clients.l3.start_run("wf_demo", inputs={"topic": "x"}, trace_id="tr_t1")
        await clients.aclose()

    asyncio.run(run())
    l2_req, l3_req = seen
    assert l2_req.url.path == "/v1/runs"
    assert json.loads(l2_req.content)["task"] == "查一下天气"
    assert l2_req.headers["X-Trace-Id"] == "tr_t1"
    assert l3_req.url.path == "/v1/workflows/wf_demo/runs"
    assert l3_req.headers["X-Trace-Id"] == "tr_t1"


def test_mock_llm_mode_does_not_require_l1():
    clients = create_clients(_mock_settings(llm_mode="mock"))

    async def run():
        result = await clients.llm.chat([{"role": "user", "content": "你好"}])
        await clients.aclose()
        return result

    result = asyncio.run(run())
    assert isinstance(result, LLMResult)
    assert result.model == "mock-llm"


def test_tracer_writes_contract_jsonl(tmp_path: Path):
    tracer = Tracer(tmp_path)
    trace_id = new_trace_id()
    event = tracer.record_event(
        trace_id=trace_id,
        name="chat",
        kind="llm",
        model="qwen3-0.6b",
        input_tokens=12,
        output_tokens=8,
        cost_usd=0.0001,
        latency_ms=42,
        attrs={"step": "synthesis"},
    )
    assert event["layer"] == "L4"
    events = tracer.read_events(trace_id)
    assert len(events) == 1
    required = {
        "ts", "trace_id", "span_id", "parent_id", "layer", "kind", "name", "model",
        "input_tokens", "output_tokens", "cost_usd", "latency_ms", "status", "error",
        "attrs",
    }
    assert required <= set(events[0])
    assert events[0]["attrs"] == {"step": "synthesis"}


def test_normalize_kind_maps_internal_aliases():
    assert normalize_kind("retrieval") == "tool"
    assert normalize_kind("sandbox") == "tool"
    assert normalize_kind("llm") == "llm"
    assert normalize_kind("unknown_kind") == "app_task"
