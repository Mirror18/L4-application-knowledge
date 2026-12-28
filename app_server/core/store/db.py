"""SQLAlchemy 2.0 异步引擎与连接池管理（PostgreSQL + asyncpg，schema 由 Flyway 迁移）。"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

DEFAULT_DATABASE_URL = "postgresql+asyncpg://aicoding:aicoding@127.0.0.1:55432/aicoding"
DEFAULT_DB_SCHEMA = "l4"

_REQUIRED_TABLES = (
    "spaces",
    "source_artifacts",
    "chunks",
    "evidences",
    "tasks",
    "task_params",
    "task_degradations",
    "task_steps",
    "task_step_arguments",
    "task_citations",
    "diff_patches",
    "chat_threads",
    "chat_thread_spaces",
    "chat_messages",
)


class Database:
    """PostgreSQL 异步连接池管理器。"""

    def __init__(self, url: str | None = None, *, schema: str | None = None) -> None:
        self.url = (
            url
            or os.environ.get("AICODING_L4_DATABASE_URL")
            or os.environ.get("AICODING_DATABASE_URL")
            or DEFAULT_DATABASE_URL
        )
        if self.url.startswith("postgresql://"):
            self.url = "postgresql+asyncpg://" + self.url[len("postgresql://"):]
        elif self.url.startswith("postgres://"):
            self.url = "postgresql+asyncpg://" + self.url[len("postgres://"):]
        if not self.url.startswith("postgresql+asyncpg://"):
            raise ValueError("仅支持 PostgreSQL（postgresql+asyncpg://...）")
        self.schema = schema or os.environ.get("AICODING_L4_DB_SCHEMA", DEFAULT_DB_SCHEMA)
        self.engine: AsyncEngine = create_async_engine(
            self.url,
            echo=False,
            future=True,
            pool_pre_ping=True,
            connect_args={"server_settings": {"search_path": f"{self.schema}, public"}},
        )
        self.sessionmaker: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine, expire_on_commit=False, class_=AsyncSession
        )

    async def init(self) -> None:
        """校验 schema 已由 Flyway 迁移到位（幂等，不执行 DDL）。"""
        async with self.engine.connect() as conn:
            missing: list[str] = []
            for table in _REQUIRED_TABLES:
                found = await conn.scalar(
                    text("SELECT to_regclass(:name)"), {"name": f"{self.schema}.{table}"}
                )
                if found is None:
                    missing.append(table)
        if missing:
            raise RuntimeError(
                f"schema {self.schema!r} 尚未迁移（缺少表: {', '.join(missing)}），"
                "请先执行 ./scripts/db-migrate.sh"
            )

    async def drop_all(self) -> None:
        """删除当前 schema 下全部表（仅用于测试清理）。"""
        async with self.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE'))

    async def ping(self) -> bool:
        """探活查询。"""
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True

    @asynccontextmanager
    async def session(self) -> AsyncIterator[AsyncSession]:
        """会话上下文：正常提交、异常回滚。"""
        async with self.sessionmaker() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    async def close(self) -> None:
        await self.engine.dispose()


def create_database(url: str | None = None, *, schema: str | None = None) -> Database:
    """按 PostgreSQL URL 创建 Database 实例。"""
    return Database(url, schema=schema)
