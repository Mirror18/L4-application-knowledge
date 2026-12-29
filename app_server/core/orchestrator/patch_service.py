"""Coding 补丁查询服务：封装补丁持久化访问，供 API 层调用。"""

from __future__ import annotations

from typing import Any

from app_server.core.models.diff import DiffPatch
from app_server.core.store.db import Database
from app_server.core.store.repository import Repositories


class PatchService:
    """任务补丁列表与单文件视图查询。"""

    def __init__(self, database: Database) -> None:
        self.database = database

    async def list_patches(self, task_id: str) -> list[DiffPatch]:
        async with self.database.session() as session:
            return await Repositories(session).tasks.list_patches(task_id)

    async def find_file(self, task_id: str, file_path: str) -> DiffPatch | None:
        patches = await self.list_patches(task_id)
        return next((p for p in patches if p.file_path == file_path), None)

    async def patch_dicts(self, task_id: str) -> list[dict[str, Any]]:
        return [p.model_dump(mode="json") for p in await self.list_patches(task_id)]
