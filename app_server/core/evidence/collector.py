"""不可篡改证据池：统一收集网页 / 代码 / 文档切片三类证据。

证据池在任务执行期间持有 `EvidenceItem`，并负责：
1. 顺序分配引用编号（`[1]`、`[2]`…）并保持编号稳定；
2. 写入数据库（证据原文只增不改）；
3. 提供 `get(index)` / `get_by_id(id)` / `all()` 供 Verifier 与前端证据抽屉查询。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app_server.core.models.evidence import EvidenceItem
from app_server.core.models.ids import new_id
from app_server.core.store.db import Database
from app_server.core.store.repository import Repositories
from app_server.core.text import sanitize_text


@dataclass
class EvidenceCollector:
    """任务级证据池收集器（内存 + 数据库双写）。"""

    database: Database | None = None
    items: list[EvidenceItem] = field(default_factory=list)
    _by_id: dict[str, EvidenceItem] = field(default_factory=dict)
    _by_index: dict[int, EvidenceItem] = field(default_factory=dict)
    _persisted: set[str] = field(default_factory=set)

    # ------------------------------------------------------------------ 收集

    def add(self, item: EvidenceItem, *, citation_index: int | None = None) -> EvidenceItem:
        """加入一条证据；相同 ID 已存在时直接返回既有条目（不覆盖原文）。"""
        item = item.model_copy(
            update={
                "uri": sanitize_text(item.uri),
                "title": sanitize_text(item.title),
                "snippet": sanitize_text(item.snippet),
            }
        )
        existing = self._by_id.get(item.id)
        if existing is not None:
            if citation_index is not None:
                self._by_index.setdefault(citation_index, existing)
            return existing
        if not item.id:
            item = item.model_copy(update={"id": new_id("evidence")})
        self.items.append(item)
        self._by_id[item.id] = item
        if citation_index is None:
            citation_index = len(self.items)
        self._by_index[citation_index] = item
        return item

    def add_many(self, items: list[EvidenceItem]) -> list[EvidenceItem]:
        return [self.add(item) for item in items]

    def index_of(self, evidence_id: str) -> int | None:
        for index, item in self._by_index.items():
            if item.id == evidence_id:
                return index
        return None

    # ------------------------------------------------------------------ 查询

    def get(self, citation_index: int) -> EvidenceItem | None:
        return self._by_index.get(citation_index)

    def get_by_id(self, evidence_id: str) -> EvidenceItem | None:
        return self._by_id.get(evidence_id)

    def all(self) -> list[EvidenceItem]:
        return list(self.items)

    def by_index(self) -> dict[int, EvidenceItem]:
        return dict(self._by_index)

    def __len__(self) -> int:
        return len(self.items)

    def __contains__(self, evidence_id: object) -> bool:
        return evidence_id in self._by_id

    # ------------------------------------------------------------------ 持久化

    async def persist(self) -> int:
        """把尚未入库的证据写入数据库，返回本次写入条数。"""
        if self.database is None:
            return 0
        written = 0
        async with self.database.session() as session:
            repos = Repositories(session)
            for item in self.items:
                if item.id in self._persisted:
                    continue
                await repos.evidences.add(item)
                self._persisted.add(item.id)
                written += 1
        return written

    # ------------------------------------------------------------------ 提示词渲染

    def render_context(self, *, max_items: int | None = None, max_chars: int = 400) -> str:
        """把证据池渲染为提示词片段：每条以 `[序号] (uri) 原文` 形式出现。"""
        lines: list[str] = []
        for index in sorted(self._by_index):
            if max_items is not None and len(lines) >= max_items:
                break
            item = self._by_index[index]
            snippet = item.snippet.strip().replace("\n", " ")
            if len(snippet) > max_chars:
                snippet = snippet[:max_chars] + "…"
            lines.append(f"[{index}] ({item.uri}) {snippet}")
        return "\n".join(lines)

    def to_dicts(self) -> list[dict[str, Any]]:
        return [item.model_dump(mode="json") for item in self.items]


__all__ = ["EvidenceCollector"]
