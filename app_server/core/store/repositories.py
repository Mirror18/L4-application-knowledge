"""仓储聚合：在单个 session 内访问全部仓储。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app_server.core.store.artifact_repository import ArtifactRepository
from app_server.core.store.evidence_repository import EvidenceRepository
from app_server.core.store.space_repository import SpaceRepository
from app_server.core.store.task_repository import TaskRepository


class Repositories:
    """仓储聚合，便于在单个 session 内访问全部仓储。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.spaces = SpaceRepository(session)
        self.artifacts = ArtifactRepository(session)
        self.evidences = EvidenceRepository(session)
        self.tasks = TaskRepository(session)
