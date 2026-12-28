"""L4 测试公共夹具：共享 PostgreSQL 测试 schema（l4_test）+ Flyway 迁移 DDL。"""
from __future__ import annotations

import asyncio
import os
os.environ.setdefault("AICODING_SSRF_ALLOWED_HOSTS", "tool.test,example.com")
from pathlib import Path

import asyncpg
import pytest

TEST_DATABASE_URL = os.environ.get(
    "AICODING_TEST_POSTGRES_URL",
    "postgresql+asyncpg://aicoding:aicoding@127.0.0.1:55432/aicoding",
)
TEST_SCHEMA = "l4_test"
os.environ.setdefault("AICODING_L4_DATABASE_URL", TEST_DATABASE_URL)
os.environ.setdefault("AICODING_L4_DB_SCHEMA", TEST_SCHEMA)
os.environ.pop("AICODING_RABBITMQ_URL", None)
os.environ.pop("AICODING_MQ_URL", None)
MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"

_TABLES = (
    "chat_feedbacks",
    "space_stats_daily",
    "chat_messages",
    "chat_thread_spaces",
    "chat_threads",
    "diff_patches",
    "task_citations",
    "task_step_arguments",
    "task_steps",
    "task_degradations",
    "task_params",
    "tasks",
    "evidences",
    "chunks",
    "source_artifacts",
    "spaces",
)


def _dsn() -> str:
    return TEST_DATABASE_URL.replace("postgresql+asyncpg://", "postgresql://", 1)


async def _ensure_schema() -> None:
    conn = await asyncpg.connect(dsn=_dsn())
    try:
        await conn.execute(f'CREATE SCHEMA IF NOT EXISTS "{TEST_SCHEMA}"')
        for table in _TABLES:
            await conn.execute(f'DROP TABLE IF EXISTS "{TEST_SCHEMA}".{table} CASCADE')
        for migration in sorted(MIGRATIONS_DIR.glob("V*__*.sql")):
            sql = migration.read_text(encoding="utf-8").replace("l4.", f"{TEST_SCHEMA}.")
            for statement in sql.split(";"):
                stmt = statement.strip()
                if stmt:
                    await conn.execute(stmt)
    finally:
        await conn.close()


async def _truncate() -> None:
    conn = await asyncpg.connect(dsn=_dsn())
    try:
        tables = ", ".join(f'"{TEST_SCHEMA}".{t}' for t in _TABLES)
        await conn.execute(f"TRUNCATE TABLE {tables} RESTART IDENTITY CASCADE")
    finally:
        await conn.close()


async def _drop_schema() -> None:
    conn = await asyncpg.connect(dsn=_dsn())
    try:
        await conn.execute(f'DROP SCHEMA IF EXISTS "{TEST_SCHEMA}" CASCADE')
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
def _schema_ready() -> None:
    asyncio.run(_ensure_schema())
    yield
    asyncio.run(_drop_schema())


@pytest.fixture(autouse=True)
def _clean_tables(_schema_ready) -> None:
    asyncio.run(_truncate())
    yield
    asyncio.run(_truncate())


def create_test_database():
    """构造指向测试 schema 的 Database（PostgreSQL 测试 schema）。"""
    from app_server.core.store import create_database

    return create_database(TEST_DATABASE_URL, schema=TEST_SCHEMA)
