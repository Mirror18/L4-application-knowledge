"""P2.3 Coding Agent Profile 测试：diff 工具、沙箱、补丁闭环、审批。"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from app_server.apps.coding import (
    CodingProfile,
    PatchGenerator,
    apply_unified_diff,
    make_unified_diff,
    parse_unified_diff,
    write_file_safely,
)
from app_server.clients import ServiceClients
from app_server.clients.l1_gateway import LLMResult
from app_server.config import Settings
from app_server.core.models.space import SpaceCreate
from app_server.core.models.task import TaskCreate
from app_server.core.orchestrator import EventStream, TaskManager
from app_server.core.spaces import SpaceEngine
from app_server.core.store import create_database, Repositories
from app_server.trace import Tracer
from tests.fakes import ContentSandbox, FakeOrchestrator, ops_content_check


from tests.conftest import create_test_database, TEST_DATABASE_URL, TEST_SCHEMA
class PatchLLM:
    """按 CURRENT_FILE 内容返回 new_content 的假 LLM（支持多轮修正）。"""

    def __init__(self, transform=None) -> None:
        self.prompts: list[str] = []
        self.transform = transform

    async def aclose(self) -> None:
        return None

    async def chat(self, messages, *, model=None, temperature=None, max_tokens=None, trace_id=None, parent_span_id=None):
        prompt = messages[-1]["content"]
        self.prompts.append(prompt)
        current = ""
        marker = "CURRENT_FILE:\n"
        if marker in prompt:
            body = prompt.split(marker, 1)[1]
            current = body.split("\nFILE_END", 1)[0]
        if self.transform is not None:
            new_content = self.transform(current, prompt)
        else:
            new_content = current.replace("return a - b", "return a + b")
        return LLMResult(
            content=json.dumps({"new_content": new_content}, ensure_ascii=False),
            model=model or "scripted",
            prompt_tokens=30,
            completion_tokens=40,
            cost_usd=0.0003,
            latency_ms=2,
        )


def _settings(**overrides) -> Settings:
    base = dict(
        chunk_size=200,
        chunk_overlap=20,
        retrieval_top_k=4,
        max_retries=0,
        retry_backoff_seconds=0.0,
    )
    base.update(overrides)
    return Settings(**base)


def _make_project(tmp_path: Path) -> Path:
    project = tmp_path / "proj"
    (project / "calc").mkdir(parents=True)
    (project / "calc" / "__init__.py").write_text("", encoding="utf-8")
    (project / "calc" / "ops.py").write_text(
        "def add(a, b):\n    return a - b\n", encoding="utf-8"
    )
    (project / "tests").mkdir()
    (project / "tests" / "test_ops.py").write_text(
        "from calc.ops import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n",
        encoding="utf-8",
    )
    return project


async def _setup(tmp_path: Path, transform=None):
    settings = _settings()
    db = create_test_database()
    await db.init()
    engine = SpaceEngine(db, settings)
    llm = PatchLLM(transform)
    clients = ServiceClients(llm=llm, settings=settings)
    stream = EventStream()
    tracer = Tracer("/tmp/l4_test_traces")
    manager = TaskManager(
        database=db, settings=settings, clients=clients, stream=stream, tracer=tracer,
        orchestrator=FakeOrchestrator(),
    )
    manager.register_profile(
        "coding",
        CodingProfile(
            space_engine=engine,
            settings=settings,
            sandbox=ContentSandbox(check=ops_content_check),
        ),
    )
    return db, engine, manager, stream, llm


# ------------------------------------------------------------------ diff 工具


def test_make_and_parse_and_apply_unified_diff():
    original = "def add(a, b):\n    return a - b\n"
    modified = "def add(a, b):\n    return a + b\n"
    diff = make_unified_diff(original, modified, file_path="calc/ops.py")
    assert diff.startswith("--- a/calc/ops.py\n+++ b/calc/ops.py\n@@")
    parsed = parse_unified_diff(diff)
    assert parsed.old_path == "a/calc/ops.py"
    assert parsed.new_path == "b/calc/ops.py"
    assert parsed.additions == 1 and parsed.deletions == 1
    assert apply_unified_diff(original, diff) == modified


def test_unified_diff_empty_when_unchanged():
    assert make_unified_diff("a\nb\n", "a\nb\n", file_path="x.py") == ""


def test_parse_unified_diff_rejects_invalid():
    with pytest.raises(ValueError):
        parse_unified_diff("")
    with pytest.raises(ValueError):
        parse_unified_diff("not a diff at all")


def test_apply_unified_diff_rejects_context_mismatch():
    original = "line1\nline2\n"
    diff = make_unified_diff("other\nline2\n", "other\nchanged\n", file_path="x.py")
    with pytest.raises(ValueError):
        apply_unified_diff(original, diff)


def test_write_file_safely_blocks_path_traversal(tmp_path: Path):
    target = write_file_safely(tmp_path, "a/b.txt", "hello")
    assert target.read_text(encoding="utf-8") == "hello"
    with pytest.raises(ValueError):
        write_file_safely(tmp_path, "../escape.txt", "bad")
    with pytest.raises(ValueError):
        write_file_safely(tmp_path, "/etc/passwd", "bad")


# ------------------------------------------------------------------ Profile 端到端


def test_coding_profile_generates_diff_runs_tests_and_waits_approval(tmp_path: Path):
    project = _make_project(tmp_path)
    code = (project / "calc" / "ops.py").read_text(encoding="utf-8")

    async def run():
        db, engine, manager, stream, llm = await _setup(tmp_path)
        space = await engine.create_space(SpaceCreate(name="repo", space_type="code_repo"))
        await engine.ingest_code_file(space.id, path="calc/ops.py", content=code)
        task = await manager.create_task(
            TaskCreate(
                app_type="coding",
                title="修复 add 函数",
                input_params={
                    "instruction": "修复 calc/ops.py 中 add 函数返回 a-b 的 bug，应返回 a+b",
                    "space_ids": [space.id],
                    "files": ["calc/ops.py"],
                    "workdir": str(project),
                },
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "waiting_approval", final.error_message

        steps = await manager.get_task_steps(task.id)
        step_types = [s.step_type for s in steps]
        assert "retrieval" in step_types and "patch" in step_types and "sandbox" in step_types
        sandbox_step = next(s for s in steps if s.step_type == "sandbox")
        assert sandbox_step.output_payload["status"] == "passed"

        # 补丁落库
        async with db.session() as session:
            patches = await Repositories(session).tasks.list_patches(task.id)
        assert len(patches) == 1
        assert patches[0].file_path == "calc/ops.py"
        assert "return a + b" in patches[0].unified_diff
        assert patches[0].sandbox_status == "passed"
        assert patches[0].review_status == "pending"

        # 沙箱工作目录已被写入修复后的文件
        assert "return a + b" in (project / "calc" / "ops.py").read_text(encoding="utf-8")

        # 审批事件已广播
        events = [e.to_dict() for e in stream.history(task.id)]
        approval_events = [e for e in events if e["event"] == "approval"]
        assert approval_events
        assert approval_events[0]["data"]["status"] == "waiting_approval"
        assert stream.is_closed(task.id) is False
        # 引用（code_file 证据）
        assert final.citations
        assert final.citations[0].evidence is not None
        assert final.citations[0].evidence.source_type == "code_file"

        # 人工审批 approve → completed + 补丁 approved
        approved = await manager.resolve_approval(task.id, decision="approve", comment="LGTM")
        assert approved.status == "completed"
        async with db.session() as session:
            patches_after = await Repositories(session).tasks.list_patches(task.id)
        assert patches_after[0].review_status == "approved"
        assert patches_after[0].reviewer_comment == "LGTM"
        assert stream.is_closed(task.id) is True
        await db.close()

    asyncio.run(run())


def test_coding_profile_reject_cancels_task(tmp_path: Path):
    project = _make_project(tmp_path)
    code = (project / "calc" / "ops.py").read_text(encoding="utf-8")

    async def run():
        db, engine, manager, stream, llm = await _setup(tmp_path)
        space = await engine.create_space(SpaceCreate(name="repo", space_type="code_repo"))
        await engine.ingest_code_file(space.id, path="calc/ops.py", content=code)
        task = await manager.create_task(
            TaskCreate(
                app_type="coding",
                title="拒绝补丁",
                input_params={
                    "instruction": "修复 add 函数",
                    "space_ids": [space.id],
                    "files": ["calc/ops.py"],
                    "workdir": str(project),
                },
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "waiting_approval"
        rejected = await manager.resolve_approval(task.id, decision="reject", comment="不对")
        assert rejected.status == "cancelled"
        async with db.session() as session:
            patches = await Repositories(session).tasks.list_patches(task.id)
        assert patches[0].review_status == "rejected"
        await db.close()

    asyncio.run(run())


def test_coding_profile_retries_after_sandbox_failure(tmp_path: Path):
    project = _make_project(tmp_path)
    code = (project / "calc" / "ops.py").read_text(encoding="utf-8")

    def transform(current: str, prompt: str) -> str:
        # 第一轮故意返回错误修改；收到失败反馈后返回正确修改
        if "测试失败" in prompt:
            return current.replace("return a - b", "return a + b")
        return current.replace("return a - b", "return a * b")

    async def run():
        db, engine, manager, stream, llm = await _setup(tmp_path, transform=transform)
        space = await engine.create_space(SpaceCreate(name="repo", space_type="code_repo"))
        await engine.ingest_code_file(space.id, path="calc/ops.py", content=code)
        task = await manager.create_task(
            TaskCreate(
                app_type="coding",
                title="带修正的修复",
                input_params={
                    "instruction": "修复 add 函数",
                    "space_ids": [space.id],
                    "files": ["calc/ops.py"],
                    "workdir": str(project),
                    "max_fix_rounds": 2,
                },
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "waiting_approval", final.error_message
        steps = await manager.get_task_steps(task.id)
        patch_steps = [s for s in steps if s.step_type == "patch"]
        assert len(patch_steps) == 2, "应在沙箱失败后重试一轮"
        assert patch_steps[0].output_payload["attempt"] == 1
        assert patch_steps[1].output_payload["attempt"] == 2
        assert "return a + b" in (project / "calc" / "ops.py").read_text(encoding="utf-8")
        await db.close()

    asyncio.run(run())


def test_coding_profile_skips_sandbox_when_no_workdir():
    async def run():
        db, engine, manager, stream, llm = await _setup(Path("/tmp"))
        space = await engine.create_space(SpaceCreate(name="repo", space_type="code_repo"))
        await engine.ingest_code_file(
            space.id, path="calc/ops.py", content="def add(a, b):\n    return a - b\n"
        )
        task = await manager.create_task(
            TaskCreate(
                app_type="coding",
                title="无沙箱",
                input_params={
                    "instruction": "修复 add",
                    "space_ids": [space.id],
                    "files": ["calc/ops.py"],
                },
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "waiting_approval"
        assert "skipped" in (final.output_result or "")
        await db.close()

    asyncio.run(run())


def test_coding_profile_no_approval_required_completes(tmp_path: Path):
    project = _make_project(tmp_path)
    code = (project / "calc" / "ops.py").read_text(encoding="utf-8")

    async def run():
        db, engine, manager, stream, llm = await _setup(tmp_path)
        space = await engine.create_space(SpaceCreate(name="repo", space_type="code_repo"))
        await engine.ingest_code_file(space.id, path="calc/ops.py", content=code)
        task = await manager.create_task(
            TaskCreate(
                app_type="coding",
                title="无需审批",
                input_params={
                    "instruction": "修复 add 函数",
                    "space_ids": [space.id],
                    "files": ["calc/ops.py"],
                    "workdir": str(project),
                    "require_approval": False,
                },
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "completed", final.error_message
        assert stream.is_closed(task.id) is True
        await db.close()

    asyncio.run(run())


def test_coding_profile_without_files_fails_with_hint():
    async def run():
        db, engine, manager, stream, llm = await _setup(Path("/tmp"))
        space = await engine.create_space(SpaceCreate(name="空仓库", space_type="code_repo"))
        task = await manager.create_task(
            TaskCreate(
                app_type="coding",
                title="无文件",
                input_params={"instruction": "随便改点东西", "space_ids": [space.id]},
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "failed"
        assert "未检索到可修改的代码文件" in (final.error_message or "")
        await db.close()

    asyncio.run(run())


def test_coding_profile_reads_local_workdir_files_and_accepts_absolute_path(tmp_path: Path):
    """显式 files 支持 workdir 内绝对路径（归一化）、本地文件读取与相对路径写入。"""
    project = _make_project(tmp_path)
    absolute = str(project / "calc" / "ops.py")

    async def run():
        db, engine, manager, stream, llm = await _setup(tmp_path)
        task = await manager.create_task(
            TaskCreate(
                app_type="coding",
                title="本地文件修复",
                input_params={
                    "instruction": "修复 add 函数",
                    "files": [absolute],
                    "workdir": str(project),
                },
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "waiting_approval", final.error_message
        steps = await manager.get_task_steps(task.id)
        retrieval = next(s for s in steps if s.step_type == "retrieval")
        assert retrieval.output_payload["files"][0]["path"] == "calc/ops.py"
        assert "return a + b" in (project / "calc" / "ops.py").read_text(encoding="utf-8")
        await db.close()

    asyncio.run(run())


def test_coding_profile_rejects_file_outside_workdir_before_llm(tmp_path: Path):
    project = _make_project(tmp_path)
    outside = tmp_path / "outside.py"
    outside.write_text("x = 1\n", encoding="utf-8")

    async def run():
        db, engine, manager, stream, llm = await _setup(tmp_path)
        task = await manager.create_task(
            TaskCreate(
                app_type="coding",
                title="越界文件",
                input_params={
                    "instruction": "随便改",
                    "files": [str(outside)],
                    "workdir": str(project),
                },
            )
        )
        final = await manager.run_task(task.id)
        assert final.status == "failed"
        assert "workdir 内" in (final.error_message or "")
        assert llm.prompts == [], "路径校验失败时不应调用 LLM"
        await db.close()

    asyncio.run(run())
