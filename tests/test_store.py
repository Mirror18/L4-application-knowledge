"""P1 存储层测试：SQLite WAL、建表幂等、CRUD、引用与补丁。"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy import text

from app_server.core.models.diff import DiffPatch
from app_server.core.models.evidence import EvidenceItem
from app_server.core.models.ids import new_id
from app_server.core.models.space import SpaceCreate
from app_server.core.models.task import TaskCreate
from app_server.core.store import Database, Repositories, create_database


def _run(coro):
    return asyncio.run(coro)


def test_id_prefixes():
    assert new_id("space").startswith("sp_")
    assert new_id("artifact").startswith("art_")
    assert new_id("chunk").startswith("chk_")
    assert new_id("evidence").startswith("ev_")
    assert new_id("task").startswith("task_")
    assert new_id("step").startswith("step_")
    assert new_id("citation").startswith("cit_")
    assert new_id("patch").startswith("patch_")
    assert new_id("thread").startswith("th_")
    assert new_id("message").startswith("msg_")


async def _init_db(url: str) -> Database:
    db = create_database(url)
    await db.init()
    await db.init()  # 幂等
    return db


def test_sqlite_init_wal_and_ping(tmp_path: Path):
    db_path = tmp_path / "l4.db"
    url = f"sqlite+aiosqlite:///{db_path}"

    async def run():
        db = await _init_db(url)
        assert await db.ping() is True
        async with db.engine.connect() as conn:
            journal = await conn.scalar(text("PRAGMA journal_mode"))
            foreign_keys = await conn.scalar(text("PRAGMA foreign_keys"))
        await db.close()
        return journal, foreign_keys

    journal, foreign_keys = _run(run())
    assert str(journal).lower() == "wal"
    assert int(foreign_keys) == 1


def test_space_crud_and_stats():
    async def run():
        db = await _init_db("sqlite+aiosqlite:///:memory:")
        async with db.session() as session:
            repos = Repositories(session)
            space = await repos.spaces.create(
                SpaceCreate(name="销售手册", space_type="document", tenant_id="t1")
            )
            assert space.id.startswith("sp_")
            fetched = await repos.spaces.get(space.id)
            assert fetched is not None and fetched.name == "销售手册"
            spaces = await repos.spaces.list(tenant_id="t1")
            assert len(spaces) == 1
            stats = await repos.spaces.stats(space.id)
            assert stats == {"artifacts": 0, "chunks": 0, "evidences": 0}
            assert await repos.spaces.delete(space.id) is True
            assert await repos.spaces.get(space.id) is None
        await db.close()

    _run(run())


def test_artifacts_and_chunks():
    async def run():
        db = await _init_db("sqlite+aiosqlite:///:memory:")
        async with db.session() as session:
            repos = Repositories(session)
            space = await repos.spaces.create(SpaceCreate(name="kb", space_type="document"))
            artifact = await repos.artifacts.create_artifact(
                space_id=space.id,
                uri="docs/guide.md",
                title="guide.md",
                content_hash="abc123",
                raw_content="# 标题\n正文内容",
                file_size_bytes=12,
            )
            assert artifact.id.startswith("art_")
            chunk = await repos.artifacts.add_chunk(
                space_id=space.id,
                artifact_id=artifact.id,
                chunk_index=0,
                content="# 标题\n正文内容",
                token_count=6,
                line_start=1,
                line_end=2,
                metadata={"embedding": [0.1, 0.2]},
            )
            assert chunk.id.startswith("chk_")
            chunks = await repos.artifacts.list_chunks(space.id)
            assert len(chunks) == 1
            assert chunks[0].extra["embedding"] == [0.1, 0.2]
            stats = await repos.spaces.stats(space.id)
            assert stats == {"artifacts": 1, "chunks": 1, "evidences": 0}
            deleted = await repos.artifacts.delete_artifact_chunks(artifact.id)
            assert deleted == 1
        await db.close()

    _run(run())


def test_evidence_immutable_by_repo():
    async def run():
        db = await _init_db("sqlite+aiosqlite:///:memory:")
        async with db.session() as session:
            repos = Repositories(session)
            space = await repos.spaces.create(SpaceCreate(name="kb", space_type="document"))
            item = EvidenceItem(
                id="ev_manual_1",
                space_id=space.id,
                source_type="doc_chunk",
                uri="docs/guide.md",
                title="guide.md",
                snippet="不可篡改原文",
                line_start=1,
                line_end=3,
            )
            created = await repos.evidences.add(item)
            assert created.id == "ev_manual_1"
            # 重复 add 不覆盖原文
            dup = await repos.evidences.add(
                EvidenceItem(
                    id="ev_manual_1",
                    space_id=space.id,
                    source_type="doc_chunk",
                    uri="other.md",
                    title="other",
                    snippet="被篡改的内容",
                )
            )
            assert dup.snippet == "不可篡改原文"
            assert await repos.evidences.count() == 1
        await db.close()

    _run(run())


def test_task_steps_citations_patches_and_threads():
    async def run():
        db = await _init_db("sqlite+aiosqlite:///:memory:")
        async with db.session() as session:
            repos = Repositories(session)
            space = await repos.spaces.create(SpaceCreate(name="kb", space_type="document"))
            ev = await repos.evidences.add(
                EvidenceItem(
                    id="ev_1",
                    space_id=space.id,
                    source_type="doc_chunk",
                    uri="docs/guide.md",
                    title="guide.md",
                    snippet="原文",
                )
            )
            task = await repos.tasks.create(
                TaskCreate(app_type="rag", title="问答", input_params={"query": "?"}),
                trace_id="tr_1",
            )
            assert task.id.startswith("task_")
            step = await repos.tasks.add_step(
                task_id=task.id, step_name="检索", step_type="retrieval"
            )
            assert step.step_index == 0
            done = await repos.tasks.finish_step(
                task.id, step.step_id, status="completed", tokens_used=10, latency_ms=5
            )
            assert done is not None and done.status == "completed"
            steps = await repos.tasks.list_steps(task.id)
            assert len(steps) == 1

            citations = await repos.tasks.add_citations(
                task_id=task.id,
                citations=[
                    {"evidence_id": ev.id, "citation_index": 1, "claim_text": "结论"},
                    {"evidence_id": ev.id, "citation_index": 2, "is_verified": False},
                ],
            )
            assert len(citations) == 2
            # 幂等覆盖
            citations2 = await repos.tasks.add_citations(
                task_id=task.id,
                citations=[{"evidence_id": ev.id, "citation_index": 1, "claim_text": "新结论"}],
            )
            assert citations2[0].claim_text == "新结论"

            await repos.tasks.update(
                task.id,
                status="completed",
                output_result="最终答案 [1]",
                total_tokens=20,
                input_tokens=12,
                output_tokens=8,
                total_cost_usd=0.001,
                latency_ms=100,
            )
            loaded = await repos.tasks.get(task.id)
            assert loaded is not None
            assert loaded.status == "completed"
            assert len(loaded.citations) == 2
            assert loaded.citations[0].evidence is not None
            assert loaded.citations[0].evidence.snippet == "原文"

            patch: DiffPatch = await repos.tasks.add_patch(
                task_id=task.id,
                file_path="app.py",
                unified_diff="--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-a\n+b",
                original_code_snippet="a",
                modified_code_snippet="b",
                sandbox_status="passed",
            )
            assert patch.id.startswith("patch_")
            updated_patch = await repos.tasks.update_patch(
                patch.id, review_status="approved", reviewer_comment="ok"
            )
            assert updated_patch is not None and updated_patch.review_status == "approved"
            patches = await repos.tasks.list_patches(task.id)
            assert len(patches) == 1

            thread = await repos.tasks.create_thread(
                title="会话", selected_space_ids=[space.id]
            )
            await repos.tasks.add_message(
                thread_id=thread.id, role="user", content="你好", trace_id="tr_1"
            )
            msgs = await repos.tasks.list_messages(thread.id)
            assert len(msgs) == 1 and msgs[0].content == "你好"
            assert len(await repos.tasks.list_threads()) == 1
            # 任务过滤
            assert len(await repos.tasks.list(app_type="rag")) == 1
            assert len(await repos.tasks.list(app_type="coding")) == 0
        await db.close()

    _run(run())
