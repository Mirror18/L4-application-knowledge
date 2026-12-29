"""证据池仓储（证据原文只增不改）。"""

from __future__ import annotations

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app_server.core.models.evidence import EvidenceItem
from app_server.core.store.mappers import evidence_to_item
from app_server.core.store.tables import CitationRow, EvidenceRow, utcnow


class EvidenceRepository:
    """证据池仓储：证据原文只增不改。"""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, item: EvidenceItem, *, evidence_id: str | None = None) -> EvidenceItem:
        existing = await self.session.get(EvidenceRow, evidence_id or item.id)
        if existing is not None:
            return evidence_to_item(existing)
        row = EvidenceRow(
            id=evidence_id or item.id,
            space_id=item.space_id,
            artifact_id=item.artifact_id,
            chunk_id=item.chunk_id,
            source_type=item.source_type,
            uri=item.uri,
            title=item.title,
            line_start=item.line_start,
            line_end=item.line_end,
            snippet=item.snippet,
            confidence=item.confidence,
            created_at=item.created_at or utcnow(),
        )
        self.session.add(row)
        await self.session.flush()
        return evidence_to_item(row)

    async def get(self, evidence_id: str) -> EvidenceItem | None:
        row = await self.session.get(EvidenceRow, evidence_id)
        return evidence_to_item(row) if row else None

    async def list_by_task(self, task_id: str) -> list[EvidenceItem]:
        stmt = (
            select(EvidenceRow)
            .join(CitationRow, CitationRow.evidence_id == EvidenceRow.id)
            .where(CitationRow.task_id == task_id)
            .order_by(CitationRow.citation_index)
        )
        rows = (await self.session.execute(stmt)).scalars().all()
        return [evidence_to_item(row) for row in rows]

    async def list_by_ids(self, evidence_ids: list[str]) -> list[EvidenceItem]:
        if not evidence_ids:
            return []
        stmt = select(EvidenceRow).where(EvidenceRow.id.in_(evidence_ids))
        rows = (await self.session.execute(stmt)).scalars().all()
        return [evidence_to_item(row) for row in rows]

    async def delete_for_artifact(self, artifact_id: str) -> int:
        result = await self.session.execute(
            delete(EvidenceRow).where(EvidenceRow.artifact_id == artifact_id)
        )
        await self.session.flush()
        return int(result.rowcount or 0)

    async def count(self, space_id: str | None = None) -> int:
        stmt = select(func.count()).select_from(EvidenceRow)
        if space_id:
            stmt = stmt.where(EvidenceRow.space_id == space_id)
        return int(await self.session.scalar(stmt) or 0)

