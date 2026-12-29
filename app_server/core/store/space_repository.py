"""知识空间仓储。"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app_server.core.models.ids import new_id
from app_server.core.models.space import SpaceCreate, SpaceRead
from app_server.core.store.mappers import space_to_read
from app_server.core.store.tables import ArtifactRow, ChunkRow, EvidenceRow, SpaceRow, utcnow


class SpaceRepository:
    """知识空间仓储。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, payload: SpaceCreate, *, space_id: str | None = None) -> SpaceRead:
        now = utcnow()
        cfg = payload.config or {}
        row = SpaceRow(
            id=space_id or payload.id or new_id("space"),
            name=payload.name,
            space_type=payload.space_type,
            description=payload.description,
            tenant_id=payload.tenant_id,
            is_public=payload.is_public,
            embedding_model=str(cfg.get("embedding_model") or "qwen3-0.6b-embedding"),
            embedding_dim=int(cfg.get("embedding_dim") or 1024),
            rerank_enabled=bool(cfg.get("rerank_enabled", True)),
            rerank_model=str(cfg.get("rerank_model") or "qwen3-0.6b-rerank"),
            retrieval_top_k=int(cfg.get("retrieval_top_k") or 6),
            chunk_size=int(cfg.get("chunk_size") or 800),
            chunk_overlap=int(cfg.get("chunk_overlap") or 100),
            dense_weight=float(cfg.get("dense_weight") or 0.50),
            bm25_weight=float(cfg.get("bm25_weight") or 0.50),
            keywords=(str(cfg["keywords"]) if cfg.get("keywords") else None),
            created_at=now,
            updated_at=now,
        )
        self.session.add(row)
        await self.session.flush()
        return space_to_read(row)

    async def get(self, space_id: str) -> SpaceRead | None:
        row = await self.session.get(SpaceRow, space_id)
        return space_to_read(row) if row else None

    async def list(self, *, tenant_id: str | None = None) -> list[SpaceRead]:
        stmt = select(SpaceRow).order_by(SpaceRow.created_at.desc())
        if tenant_id:
            stmt = stmt.where(SpaceRow.tenant_id == tenant_id)
        rows = (await self.session.execute(stmt)).scalars().all()
        return [space_to_read(row) for row in rows]

    async def delete(self, space_id: str) -> bool:
        row = await self.session.get(SpaceRow, space_id)
        if row is None:
            return False
        await self.session.delete(row)
        await self.session.flush()
        return True

    async def stats(self, space_id: str) -> dict[str, int]:
        """统计空间的资产、切片与证据数量。"""
        artifacts = await self.session.scalar(
            select(func.count()).select_from(ArtifactRow).where(ArtifactRow.space_id == space_id)
        )
        chunks = await self.session.scalar(
            select(func.count()).select_from(ChunkRow).where(ChunkRow.space_id == space_id)
        )
        evidences = await self.session.scalar(
            select(func.count()).select_from(EvidenceRow).where(EvidenceRow.space_id == space_id)
        )
        return {
            "artifacts": int(artifacts or 0),
            "chunks": int(chunks or 0),
            "evidences": int(evidences or 0),
        }

