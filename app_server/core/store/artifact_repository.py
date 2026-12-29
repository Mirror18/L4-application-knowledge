"""原始资产与切片仓储（含 pgvector 向量检索）。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app_server.core.models.ids import new_id
from app_server.core.store.tables import ArtifactRow, ChunkRow


class ArtifactRepository:
    """原始资产与切片仓储。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create_artifact(
        self,
        *,
        space_id: str,
        uri: str,
        title: str,
        content_hash: str,
        raw_content: str,
        file_size_bytes: int = 0,
        metadata: dict[str, Any] | None = None,
        artifact_id: str | None = None,
    ) -> ArtifactRow:
        meta = metadata or {}
        row = ArtifactRow(
            id=artifact_id or new_id("artifact"),
            space_id=space_id,
            uri=uri,
            title=title,
            content_hash=content_hash,
            raw_content=raw_content,
            file_size_bytes=file_size_bytes,
            status="indexed",
            mime_type=str(meta.get("mime_type") or "text/plain"),
            source_url=meta.get("source_url"),
            author=meta.get("author"),
            char_count=int(meta.get("char_count") or len(raw_content or "")),
            kind=str(meta.get("kind") or "document"),
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def add_chunk(
        self,
        *,
        space_id: str,
        artifact_id: str,
        chunk_index: int,
        content: str,
        token_count: int,
        embedding: list[float],
        line_start: int | None = None,
        line_end: int | None = None,
        metadata: dict[str, Any] | None = None,
        chunk_id: str | None = None,
    ) -> ChunkRow:
        meta = metadata or {}
        row = ChunkRow(
            id=chunk_id or new_id("chunk"),
            space_id=space_id,
            artifact_id=artifact_id,
            chunk_index=chunk_index,
            content=content,
            token_count=token_count,
            line_start=line_start,
            line_end=line_end,
            embedding=list(embedding),
            section_title=meta.get("section_title"),
            chunk_strategy=str(meta.get("chunk_strategy") or "fixed_size"),
            prev_chunk_id=meta.get("prev_chunk_id"),
            next_chunk_id=meta.get("next_chunk_id"),
            kind=str(meta.get("kind") or "document"),
        )
        self.session.add(row)
        await self.session.flush()
        return row

    async def list_artifacts(self, space_id: str) -> list[ArtifactRow]:
        stmt = select(ArtifactRow).where(ArtifactRow.space_id == space_id)
        return list((await self.session.execute(stmt)).scalars().all())

    async def find_artifact_by_uri(self, space_id: str, uri: str) -> ArtifactRow | None:
        stmt = select(ArtifactRow).where(
            ArtifactRow.space_id == space_id, ArtifactRow.uri == uri
        )
        return (await self.session.execute(stmt)).scalars().first()

    async def delete_artifact_chunks(self, artifact_id: str) -> int:
        result = await self.session.execute(
            delete(ChunkRow).where(ChunkRow.artifact_id == artifact_id)
        )
        await self.session.flush()
        return int(result.rowcount or 0)

    async def search_chunks(
        self,
        space_ids: list[str],
        query_embedding: list[float],
        *,
        artifact_ids: list[str] | None = None,
        limit: int | None = None,
    ) -> list[tuple[ChunkRow, ArtifactRow, float]]:
        """在指定空间内用 pgvector 计算向量相似度（1 - cosine distance），并限制候选集大小。"""
        if not space_ids:
            return []
        distance = ChunkRow.embedding.cosine_distance(list(query_embedding)).label("distance")
        stmt = (
            select(ChunkRow, ArtifactRow, distance)
            .join(ArtifactRow, ArtifactRow.id == ChunkRow.artifact_id)
            .where(ChunkRow.space_id.in_(space_ids))
        )
        if artifact_ids:
            stmt = stmt.where(ChunkRow.artifact_id.in_(artifact_ids))
        stmt = stmt.order_by(distance)
        if limit is not None and limit > 0:
            stmt = stmt.limit(limit)
        result = await self.session.execute(stmt)
        return [
            (chunk, artifact, 1.0 - float(dist))
            for chunk, artifact, dist in result.all()
        ]

    async def list_chunks(
        self,
        space_id: str,
        *,
        artifact_id: str | None = None,
    ) -> list[ChunkRow]:
        stmt = select(ChunkRow).where(ChunkRow.space_id == space_id)
        if artifact_id:
            stmt = stmt.where(ChunkRow.artifact_id == artifact_id)
        stmt = stmt.order_by(ChunkRow.artifact_id, ChunkRow.chunk_index)
        return list((await self.session.execute(stmt)).scalars().all())

