"""RAG 会话线程服务：封装线程/消息的持久化访问，供 API 层调用。"""

from __future__ import annotations

from typing import Any

from app_server.core.store.db import Database
from app_server.core.store.repository import Repositories


class ThreadService:
    """会话线程与消息查询/创建（API 层不直接触碰 Repository）。"""

    def __init__(self, database: Database) -> None:
        self.database = database

    async def exists(self, thread_id: str) -> bool:
        async with self.database.session() as session:
            return await Repositories(session).tasks.get_thread(thread_id) is not None

    async def space_ids(self, thread_id: str) -> list[str]:
        async with self.database.session() as session:
            return await Repositories(session).tasks.thread_space_ids(thread_id)

    async def create(self, *, title: str, selected_space_ids: list[str]) -> dict[str, Any]:
        async with self.database.session() as session:
            repos = Repositories(session)
            row = await repos.tasks.create_thread(
                title=title, selected_space_ids=selected_space_ids
            )
            space_ids = await repos.tasks.thread_space_ids(row.id)
        return {
            "id": row.id,
            "title": row.title,
            "selected_space_ids": space_ids,
            "created_at": row.created_at.isoformat(),
        }

    async def list_threads(self) -> list[dict[str, Any]]:
        async with self.database.session() as session:
            repos = Repositories(session)
            rows = await repos.tasks.list_threads()
            out: list[dict[str, Any]] = []
            for row in rows:
                out.append(
                    {
                        "id": row.id,
                        "title": row.title,
                        "selected_space_ids": await repos.tasks.thread_space_ids(row.id),
                        "created_at": row.created_at.isoformat(),
                    }
                )
            return out

    async def list_messages(self, thread_id: str) -> list[dict[str, Any]] | None:
        async with self.database.session() as session:
            repos = Repositories(session)
            thread = await repos.tasks.get_thread(thread_id)
            if thread is None:
                return None
            messages = await repos.tasks.list_messages(thread_id)
        return [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "tokens_used": m.tokens_used,
                "cost_usd": float(m.cost_usd or 0),
                "trace_id": m.trace_id,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ]
