"""L4 独立运行模式与编排适配器替换测试。"""

from __future__ import annotations

import yaml
from fastapi.testclient import TestClient

from app_server.api.app import create_app
from app_server.clients import ServiceClients
from app_server.clients.l3_workflow import L3WorkflowClient
from app_server.clients.mock_llm import MockLLMClient
from app_server.config import Settings
from app_server.core.models.task import TaskCreate
from app_server.core.orchestrator import (
    LocalTaskOrchestrator,
    TaskManager,
    WORKFLOW_APPROVAL,
    WORKFLOW_DIRECT,
)
from app_server.core.orchestrator.orchestrator import (
    L3TaskOrchestrator,
    _approval_workflow_yaml,
    _direct_workflow_yaml,
)
from tests.conftest import create_test_database
from tests.fakes import ContentSandbox
from tests.integration.test_orchestrator import DemoProfile, FailingProfile


def _local_settings(**overrides) -> Settings:
    base = dict(
        llm_mode="mock",
        orchestrator_mode="local",
        request_timeout_seconds=5.0,
        max_retries=0,
        retry_backoff_seconds=0.0,
    )
    base.update(overrides)
    return Settings(**base)


async def test_local_orchestrator_enables_l4_without_l3():
    """AICODING_ORCHESTRATOR_MODE=local 时 TaskManager 使用进程内编排，不依赖 L3。"""
    db = create_test_database()
    settings = _local_settings()
    manager = TaskManager(
        database=db,
        settings=settings,
        clients=ServiceClients(llm=MockLLMClient(), settings=settings),
    )
    assert isinstance(manager.orchestrator, LocalTaskOrchestrator)
    manager.register_profile("rag", DemoProfile())
    try:
        task = await manager.create_task(
            TaskCreate(app_type="rag", title="独立运行", input_params={})
        )
        done = await manager.run_task(task.id)
        assert done.status == "completed"
        assert done.output_result
        assert manager.orchestrator.runs
    finally:
        await db.close()


async def test_local_orchestrator_failure_maps_to_failed():
    db = create_test_database()
    settings = _local_settings()
    manager = TaskManager(
        database=db,
        settings=settings,
        clients=ServiceClients(llm=MockLLMClient(), settings=settings),
    )
    manager.register_profile("rag", FailingProfile())
    try:
        task = await manager.create_task(
            TaskCreate(app_type="rag", title="失败", input_params={})
        )
        done = await manager.run_task(task.id)
        assert done.status == "failed"
        assert "模拟下游失败" in (done.error_message or "")
    finally:
        await db.close()


def test_local_mode_api_health_and_info():
    """local 模式下应用可启动并由 /v1/system/info 暴露编排模式。"""
    app = create_app(settings=_local_settings())
    with TestClient(app) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        info = client.get("/v1/system/info").json()
        assert info["orchestrator_mode"] == "local"


def test_internal_callback_stays_open():
    """内部回调不做鉴权：不存在任务返回 404 task_not_found。"""
    app = create_app(settings=_local_settings(), coding_sandbox=ContentSandbox())
    with TestClient(app) as client:
        resp = client.post(
            "/internal/orchestration/tasks/execute", json={"task_id": "task_nonexistent"}
        )
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "task_not_found"


def test_workflow_yaml_parses_and_has_no_auth_headers():
    direct = yaml.safe_load(_direct_workflow_yaml("http://l4:8400"))
    approval = yaml.safe_load(_approval_workflow_yaml("http://l4:8400"))
    assert direct["steps"][0]["params"]["url"] == "http://l4:8400/internal/orchestration/tasks/execute"
    assert "headers" not in direct["steps"][0]["params"]
    assert approval["steps"][0]["type"] == "tool"
    assert {s["id"] for s in approval["steps"]} >= {
        "execute_profile", "approval_gate", "finalize_approve", "finalize_reject"
    }


def test_workflow_ids_configurable_in_l3_adapter():
    settings = _local_settings(
        workflow_direct_id="wf_custom_direct",
        workflow_approval_id="wf_custom_approval",
    )
    orch = L3TaskOrchestrator(settings, L3WorkflowClient(settings))
    assert orch.map_workflow_id(WORKFLOW_DIRECT) == "wf_custom_direct"
    assert orch.map_workflow_id(WORKFLOW_APPROVAL) == "wf_custom_approval"
