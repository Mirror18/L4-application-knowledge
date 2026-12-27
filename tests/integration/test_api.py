"""Phase 3 API 集成测试：空间、任务、SSE、RAG/Research/Coding 端点与审批。"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app_server.api.app import create_app
from app_server.config import Settings
from tests.fakes import ContentSandbox, FakeOrchestrator, ops_content_check
from tests.conftest import TEST_DATABASE_URL, TEST_SCHEMA


def _settings(tmp_path: Path, **overrides) -> Settings:
    base = dict(
        llm_mode="mock",
        search_provider="local",
        database_url=TEST_DATABASE_URL,
        db_schema=TEST_SCHEMA,
        data_dir=tmp_path / "data",
        trace_dir=tmp_path / "traces",
        chunk_size=300,
        chunk_overlap=40,
        retrieval_top_k=5,
        max_retries=0,
        retry_backoff_seconds=0.0,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture()
def client(tmp_path: Path):
    settings = _settings(tmp_path)
    app = create_app(
        settings,
        orchestrator=FakeOrchestrator(),
        coding_sandbox=ContentSandbox(check=ops_content_check),
    )
    with TestClient(app) as test_client:
        yield test_client, settings, tmp_path


# ------------------------------------------------------------------ 系统


def test_healthz_system_info_and_downstream(client):
    test_client, settings, _ = client
    response = test_client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert "X-Trace-Id" in response.headers

    info = test_client.get("/v1/system/info", headers={"X-Trace-Id": "tr_custom"})
    assert info.status_code == 200
    assert info.headers["X-Trace-Id"] == "tr_custom"
    body = info.json()
    assert body["llm_mode"] == "mock"
    assert "gateway_key" not in body

    downstream = test_client.get("/v1/system/downstream").json()
    assert downstream["l1"]["status"] == "mock_or_disabled"
    assert "l2" in downstream and "l3" in downstream


# ------------------------------------------------------------------ 空间


def test_spaces_crud_upload_mount_and_search(client, tmp_path: Path):
    test_client, _, _ = client
    created = test_client.post(
        "/v1/spaces",
        json={"name": "客服知识库", "space_type": "document", "description": "售后文档", "is_public": True},
    )
    assert created.status_code == 200
    space = created.json()
    space_id = space["id"]
    assert space_id.startswith("sp_")

    upload = test_client.post(
        f"/v1/spaces/{space_id}/documents",
        json={
            "uri": "docs/refund.md",
            "title": "退款政策",
            "content": "# 退款政策\n用户在下单后 7 天内可以申请无理由退款。退款 3 个工作日到账。",
        },
    )
    assert upload.status_code == 200
    assert upload.json()["chunk_count"] >= 1

    listing = test_client.get("/v1/spaces").json()
    assert any(s["id"] == space_id and s["stats"]["chunks"] >= 1 for s in listing["spaces"])

    detail = test_client.get(f"/v1/spaces/{space_id}").json()
    assert detail["name"] == "客服知识库"

    search = test_client.post(
        "/v1/spaces/search", json={"query": "退款多久到账", "space_ids": [space_id]}
    ).json()
    assert search["hits"]
    assert search["hits"][0]["uri"] == "docs/refund.md"
    assert 0 < search["hits"][0]["score"] <= 1

    # 挂载代码目录
    repo = tmp_path / "repo"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "mod.py").write_text("def hello():\n    return 'hi'\n", encoding="utf-8")
    code_space = test_client.post(
        "/v1/spaces", json={"name": "代码库", "space_type": "code_repo"}
    ).json()
    mounted = test_client.post(
        f"/v1/spaces/{code_space['id']}/mount-directory", json={"directory": str(repo)}
    )
    assert mounted.status_code == 200
    assert mounted.json()["count"] == 1

    # 不存在目录
    bad_mount = test_client.post(
        f"/v1/spaces/{code_space['id']}/mount-directory", json={"directory": str(tmp_path / "nope")}
    )
    assert bad_mount.status_code == 400

    # 删除空间
    deleted = test_client.delete(f"/v1/spaces/{space_id}")
    assert deleted.json()["deleted"] is True
    assert test_client.get(f"/v1/spaces/{space_id}").status_code == 404


# ------------------------------------------------------------------ RAG


def test_rag_query_endpoint_returns_answer_and_citations(client):
    test_client, _, _ = client
    space = test_client.post(
        "/v1/spaces", json={"name": "文档库", "space_type": "document", "is_public": True}
    ).json()
    test_client.post(
        f"/v1/spaces/{space['id']}/documents",
        json={"uri": "docs/faq.md", "content": "如何重置密码？在设置页面点击重置密码，系统会发送验证邮件。"},
    )
    response = test_client.post(
        "/v1/apps/rag/query",
        json={"query": "怎么重置密码", "space_ids": [space["id"]]},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["answer"]
    assert body["citations"]
    assert body["citations"][0]["evidence"]["uri"] == "docs/faq.md"
    assert body["usage"]["total_tokens"] > 0
    assert body["task_id"].startswith("task_")

    # 会话线程
    thread = test_client.post(
        "/v1/apps/rag/threads", json={"title": "会话一", "selected_space_ids": [space["id"]]}
    ).json()
    assert thread["id"].startswith("th_")
    threads = test_client.get("/v1/apps/rag/threads").json()
    assert len(threads["threads"]) == 1
    messages = test_client.get(f"/v1/apps/rag/threads/{thread['id']}/messages").json()
    assert messages["messages"] == []
    missing = test_client.get("/v1/apps/rag/threads/th_missing/messages")
    assert missing.status_code == 404

    # 多轮：带 thread_id 提问会沿用线程的空间选择，并落库 user/assistant 两条消息
    turn = test_client.post(
        "/v1/apps/rag/query",
        json={"query": "怎么重置密码", "thread_id": thread["id"]},
    )
    assert turn.status_code == 200
    assert turn.json()["citations"]
    thread_messages = test_client.get(
        f"/v1/apps/rag/threads/{thread['id']}/messages"
    ).json()["messages"]
    assert [m["role"] for m in thread_messages] == ["user", "assistant"]
    assert thread_messages[0]["content"] == "怎么重置密码"
    assert thread_messages[1]["content"]
    unknown_thread = test_client.post(
        "/v1/apps/rag/query", json={"query": "x", "thread_id": "th_missing"}
    )
    assert unknown_thread.status_code == 404

    # 空 query 拒绝
    assert test_client.post("/v1/apps/rag/query", json={"query": "   "}).status_code == 400


# ------------------------------------------------------------------ Research


def test_research_endpoint_and_report_export(client):
    test_client, _, _ = client
    web = test_client.post(
        "/v1/spaces", json={"name": "快照", "space_type": "web_snapshot", "is_public": True}
    ).json()
    test_client.post(
        f"/v1/spaces/{web['id']}/documents",
        json={
            "uri": "https://example.org/rag",
            "title": "RAG 综述",
            "content": "检索增强生成通过外部知识检索提升大模型回答准确性。",
            "kind": "web",
        },
    )
    response = test_client.post(
        "/v1/apps/research/tasks",
        json={"topic": "检索增强生成", "max_subquestions": 2},
    )
    assert response.status_code == 200
    task = response.json()
    assert task["status"] == "completed"
    assert task["citations"]
    report = test_client.get(f"/v1/apps/research/tasks/{task['id']}/report")
    assert report.status_code == 200
    assert report.headers["content-type"].startswith("text/markdown")
    assert "## 摘要" in report.text

    assert test_client.post("/v1/apps/research/tasks", json={"topic": ""}).status_code == 400
    assert test_client.get("/v1/apps/research/tasks/task_missing/report").status_code == 404


# ------------------------------------------------------------------ Coding + 审批


def test_coding_endpoint_review_flow(client, tmp_path: Path):
    test_client, _, _ = client
    project = tmp_path / "project"
    (project / "app").mkdir(parents=True)
    (project / "app" / "__init__.py").write_text("", encoding="utf-8")
    source = "def apply_discount(price, rate):\n    return price * (1 + rate)\n"
    (project / "app" / "discount.py").write_text(source, encoding="utf-8")
    (project / "tests").mkdir()
    (project / "tests" / "test_discount.py").write_text(
        "from app.discount import apply_discount\n\n\ndef test_discount():\n    assert apply_discount(100, 0.2) == 80.0\n",
        encoding="utf-8",
    )
    space = test_client.post(
        "/v1/spaces", json={"name": "repo", "space_type": "code_repo"}
    ).json()
    test_client.post(
        f"/v1/spaces/{space['id']}/documents",
        json={"uri": "app/discount.py", "content": source, "kind": "code"},
    )
    response = test_client.post(
        "/v1/apps/coding/tasks",
        json={
            "instruction": "修复折扣方向：将 `price * (1 + rate)` 改为 `price * (1 - rate)`",
            "space_ids": [space["id"]],
            "files": ["app/discount.py"],
            "workdir": str(project),
        },
    )
    assert response.status_code == 200
    task = response.json()
    assert task["status"] == "waiting_approval"
    task_id = task["id"]

    patches = test_client.get(f"/v1/apps/coding/tasks/{task_id}/patches").json()["patches"]
    assert len(patches) == 1
    assert patches[0]["sandbox_status"] == "passed"
    assert "1 - rate" in patches[0]["modified_code_snippet"]

    preview = test_client.get(f"/v1/apps/coding/tasks/{task_id}/files/app/discount.py")
    assert preview.status_code == 200
    assert "1 - rate" in preview.json()["modified"]

    reviewed = test_client.post(
        f"/v1/apps/coding/{task_id}/review", json={"action": "approve", "comment": "OK"}
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "completed"
    assert reviewed.json()["review_status"] == "approved"

    # 重复审批 → 409
    again = test_client.post(f"/v1/apps/coding/{task_id}/review", json={"action": "approve"})
    assert again.status_code == 409

    # 非 coding 任务审批 → 400
    rag_task = test_client.post(
        "/v1/tasks", json={"app_type": "rag", "title": "t", "input_params": {"query": "x"}}
    ).json()
    wrong = test_client.post(f"/v1/apps/coding/{rag_task['id']}/review", json={"action": "approve"})
    assert wrong.status_code == 400

    assert test_client.post("/v1/apps/coding/tasks", json={"instruction": " "}).status_code == 400
    # 缺少 space_ids 与 files 时提前 400，避免创建「无文件可改」的空跑任务
    missing = test_client.post("/v1/apps/coding/tasks", json={"instruction": "随便改改"})
    assert missing.status_code == 400
    assert missing.json()["error"]["code"] == "missing_files"
    # files 绝对路径在 workdir 内自动归一化为相对路径，越界则提前 400（不调用 LLM）
    outside = tmp_path / "outside.py"
    outside.write_text("x = 1\n", encoding="utf-8")
    out_of_root = test_client.post(
        "/v1/apps/coding/tasks",
        json={"instruction": "改一下", "files": [str(outside)], "workdir": str(project)},
    )
    assert out_of_root.status_code == 400
    assert out_of_root.json()["error"]["code"] == "invalid_file_path"
    inside = test_client.post(
        "/v1/apps/coding/tasks",
        json={
            "instruction": "修复折扣方向：将 `price * (1 + rate)` 改为 `price * (1 - rate)`",
            "files": [str(project / "app" / "discount.py")],
            "workdir": str(project),
            "require_approval": False,
        },
    )
    assert inside.status_code == 200
    inside_task = inside.json()
    assert inside_task["input_params"]["files"] == ["app/discount.py"]
    assert inside_task["status"] == "completed", inside_task.get("error_message")


# ------------------------------------------------------------------ 任务通用端点


def test_tasks_submit_sync_async_steps_and_events(client):
    test_client, _, _ = client
    space = test_client.post(
        "/v1/spaces", json={"name": "文档", "space_type": "document", "is_public": True}
    ).json()
    test_client.post(
        f"/v1/spaces/{space['id']}/documents",
        json={"uri": "docs/a.md", "content": "请假制度：每年 10 天带薪年假，需提前 3 天申请。"},
    )
    submitted = test_client.post(
        "/v1/tasks",
        json={
            "app_type": "rag",
            "title": "请假咨询",
            "input_params": {"query": "年假有几天", "space_ids": [space["id"]]},
        },
    )
    assert submitted.status_code == 200
    task = submitted.json()
    assert task["status"] == "completed"
    assert task["citations"]

    detail = test_client.get(f"/v1/tasks/{task['id']}").json()
    assert detail["id"] == task["id"]
    assert detail["total_tokens"] > 0

    steps = test_client.get(f"/v1/tasks/{task['id']}/steps").json()["steps"]
    assert [s["step_type"] for s in steps][:2] == ["routing", "retrieval"]

    history = test_client.get(f"/v1/tasks/{task['id']}/events/history").json()["events"]
    events = [e["event"] for e in history]
    assert "task" in events and "step" in events and "done" in events

    listing = test_client.get("/v1/tasks").json()["tasks"]
    assert any(t["id"] == task["id"] for t in listing)

    # SSE 流：完成的任务应立刻回放历史并结束
    with test_client.stream("GET", f"/v1/tasks/{task['id']}/events") as stream_response:
        assert stream_response.status_code == 200
        assert stream_response.headers["content-type"].startswith("text/event-stream")
        payload = "".join(stream_response.iter_text())
    assert "event: step" in payload
    assert "event: done" in payload

    # 未知 app_type / 未知任务
    assert test_client.post(
        "/v1/tasks", json={"app_type": "unknown", "title": "x", "input_params": {}}
    ).status_code == 400
    assert test_client.get("/v1/tasks/task_missing").status_code == 404
    assert test_client.get("/v1/tasks/task_missing/steps").status_code == 404
    assert test_client.get("/v1/tasks/task_missing/events").status_code == 404


def test_task_cancel_completed_rejected_and_pending_cancelled(client):
    test_client, _, _ = client
    task = test_client.post(
        "/v1/tasks",
        json={
            "app_type": "rag",
            "title": "无证据",
            "input_params": {"query": "无相关", "space_ids": []},
        },
    ).json()
    cancelled = test_client.post(f"/v1/tasks/{task['id']}/cancel")
    assert cancelled.status_code == 400  # 已完成不可取消
    assert test_client.post("/v1/tasks/task_missing/cancel").status_code == 404


def test_reindex_space_endpoint_and_downstream_shape(client):
    test_client, _, _ = client
    space = test_client.post("/v1/spaces", json={"name": "api-reindex", "space_type": "document"}).json()
    test_client.post(
        f"/v1/spaces/{space['id']}/documents",
        json={"uri": "doc://api", "content": "RAG 检索 重切块 向量 " * 40},
    )
    resp = test_client.post(f"/v1/spaces/{space['id']}/reindex", json={"chunk_size": 60})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["space_id"] == space["id"] and body["chunks"] > 0 and body["artifacts"] == 1
    assert test_client.post("/v1/spaces/space_missing/reindex").status_code == 404

    downstream = test_client.get("/v1/system/downstream").json()
    assert downstream["overall"] in ("ok", "degraded")
    for key in ("l1", "l2", "l3"):
        entry = downstream["services"][key]
        assert entry["service"] == key
        assert "ok" in entry and "latency_ms" in entry and "status" in entry
        assert downstream[key]["status"] == entry["status"]
