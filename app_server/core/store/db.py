"""SQLAlchemy 2.0 异步引擎与连接池管理（SQLite WAL / PostgreSQL 双引擎）。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from sqlalchemy import event, inspect, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from app_server.core.store.tables import Base


def _migrate_tasks_columns(sync_conn) -> None:  # noqa: ANN001
    """旧库补 tasks 新增列（create_all 不会给已存在的表加列）。"""
    columns = {col["name"] for col in inspect(sync_conn).get_columns("tasks")}
    if "l3_run_id" not in columns:
        sync_conn.execute(text("ALTER TABLE tasks ADD COLUMN l3_run_id VARCHAR(64)"))
    if "span_id" not in columns:
        sync_conn.execute(text("ALTER TABLE tasks ADD COLUMN span_id VARCHAR(64)"))


class Database:
    """数据库连接管理器。

    - SQLite：自动开启 WAL、外键约束；`:memory:` 使用 StaticPool 共享连接。
    - PostgreSQL：使用 asyncpg 连接池。
    """

    def __init__(self, url: str) -> None:
        self.url = url
        self._is_sqlite = url.startswith("sqlite")
        self._is_memory = ":memory:" in url
        kwargs: dict = {"echo": False, "future": True, "pool_pre_ping": True}
        if self._is_memory:
            kwargs["poolclass"] = StaticPool
            kwargs["connect_args"] = {"check_same_thread": False}
        self.engine: AsyncEngine = create_async_engine(url, **kwargs)
        self.sessionmaker: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine, expire_on_commit=False, class_=AsyncSession
        )
        if self._is_sqlite:
            self._register_sqlite_pragmas()

    def _register_sqlite_pragmas(self) -> None:
        @event.listens_for(self.engine.sync_engine, "connect")
        def _set_pragma(dbapi_connection, connection_record):  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            if not self._is_memory:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    async def init(self) -> None:
        """创建所有表（幂等），并对既有库做轻量列迁移。"""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            await conn.run_sync(_migrate_tasks_columns)

    async def drop_all(self) -> None:
        """删除所有表（仅用于测试）。"""
        async with self.engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)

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


def create_database(url: str) -> Database:
    """按 DATABASE_URL 创建 Database 实例。"""
    return Database(url)
