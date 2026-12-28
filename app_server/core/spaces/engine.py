"""知识空间引擎：空间管理、文档/代码/网页入库、Dense+BM25 混合检索。"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app_server.config import Settings
from app_server.core.models.evidence import EvidenceItem
from app_server.core.models.ids import new_id
from app_server.core.models.space import SpaceCreate, SpaceRead
from app_server.core.spaces.chunking import chunk_text
from app_server.core.spaces.embedding_provider import (
    EmbeddingProvider,
    HashEmbeddingProvider,
    build_embedding_provider,
)
from app_server.core.spaces.embeddings import embed_text, cosine_similarity
from app_server.core.spaces.text import count_tokens, tokenize
from app_server.core.text import sanitize_text
from app_server.core.store.db import Database
from app_server.core.store.repository import Repositories
from app_server.core.store.tables import ArtifactRow, ChunkRow

_CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".jsx", ".vue", ".java", ".go", ".rs", ".rb",
    ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".php", ".sh", ".sql", ".yaml",
    ".yml", ".toml", ".json", ".md", ".txt",
}


class SpaceNotFoundError(LookupError):
    """空间不存在。"""


@dataclass
class SearchOptions:
    """检索策略参数（默认行为与旧版一致：0.5/0.5 融合、无 rerank）。"""

    dense_weight: float = 0.5
    bm25_weight: float = 0.5
    top_k: int | None = None
    artifact_ids: list[str] | None = None
    space_type: str | None = None
    tenant_id: str | None = None
    rerank: bool | None = None
    rerank_model: str | None = None


@dataclass
class RetrievedChunk:
    """一次检索命中的切片与融合得分。"""

    chunk_id: str
    space_id: str
    artifact_id: str
    content: str
    uri: str
    title: str
    line_start: int | None = None
    line_end: int | None = None
    dense_score: float = 0.0
    bm25_score: float = 0.0
    score: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_evidence(self, *, evidence_id: str | None = None) -> EvidenceItem:
        """把命中切片转为不可篡改的证据（原文 = 切片内容）。"""
        source_type = "code_file" if self.metadata.get("kind") == "code" else "doc_chunk"
        return EvidenceItem(
            id=evidence_id or new_id("evidence"),
            space_id=self.space_id,
            artifact_id=self.artifact_id,
            chunk_id=self.chunk_id,
            source_type=source_type,  # type: ignore[arg-type]
            uri=self.uri,
            title=self.title,
            line_start=self.line_start,
            line_end=self.line_end,
            snippet=self.content,
            confidence=round(max(0.0, min(1.0, self.score)), 4),
        )


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class SpaceEngine:
    """知识空间引擎：统一承载文档、代码仓库与网页快照。"""

    def __init__(
        self,
        database: Database,
        settings: Settings,
        *,
        embedding_provider: EmbeddingProvider | None = None,
        llm_client: Any = None,
        tracer: Any = None,
    ) -> None:
        self.database = database
        self.settings = settings
        self.embedding_provider: EmbeddingProvider = embedding_provider or build_embedding_provider(
            settings, l1_client=llm_client, tracer=tracer
        )
        self.llm_client = llm_client
        self.tracer = tracer

    # ------------------------------------------------------------------ 空间管理

    async def create_space(self, payload: SpaceCreate, *, space_id: str | None = None) -> SpaceRead:
        async with self.database.session() as session:
            repos = Repositories(session)
            return await repos.spaces.create(payload, space_id=space_id)

    async def get_space(self, space_id: str) -> SpaceRead:
        async with self.database.session() as session:
            space = await Repositories(session).spaces.get(space_id)
        if space is None:
            raise SpaceNotFoundError(f"知识空间不存在: {space_id}")
        return space

    async def list_spaces(self, *, tenant_id: str | None = None) -> list[SpaceRead]:
        async with self.database.session() as session:
            return await Repositories(session).spaces.list(tenant_id=tenant_id)

    async def space_stats(self, space_id: str) -> dict[str, int]:
        async with self.database.session() as session:
            return await Repositories(session).spaces.stats(space_id)

    async def delete_space(self, space_id: str) -> bool:
        async with self.database.session() as session:
            return await Repositories(session).spaces.delete(space_id)

    # ------------------------------------------------------------------ 入库

    async def ingest_document(
        self,
        space_id: str,
        *,
        uri: str,
        title: str | None = None,
        content: str,
        kind: str = "document",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """把一个文档/代码/快照文本切片入库，返回统计信息。"""
        content = sanitize_text(content)
        space = await self.get_space(space_id)
        content_hash = _sha256(content)
        drafts = chunk_text(
            content,
            size=int(space.config.get("chunk_size") or self.settings.chunk_size),
            overlap=int(space.config.get("chunk_overlap") or self.settings.chunk_overlap),
        )
        async with self.database.session() as session:
            repos = Repositories(session)
            artifact = await repos.artifacts.find_artifact_by_uri(space_id, uri)
            if artifact is not None:
                # 内容未变化则跳过重建
                if artifact.content_hash == content_hash:
                    chunks = await repos.artifacts.list_chunks(space_id, artifact_id=artifact.id)
                    return {
                        "artifact_id": artifact.id,
                        "chunk_count": len(chunks),
                        "skipped": True,
                        "content_hash": content_hash,
                    }
                await repos.artifacts.delete_artifact_chunks(artifact.id)
                await repos.evidences.delete_for_artifact(artifact.id)
                artifact.content_hash = content_hash
                artifact.raw_content = content
                artifact.title = title or artifact.title
                artifact.file_size_bytes = len(content.encode("utf-8"))
                artifact.kind = kind
                artifact.char_count = len(content)
                meta = metadata or {}
                if meta.get("mime_type"):
                    artifact.mime_type = str(meta["mime_type"])
                if meta.get("source_url"):
                    artifact.source_url = str(meta["source_url"])
                if meta.get("author"):
                    artifact.author = str(meta["author"])
            else:
                artifact = await repos.artifacts.create_artifact(
                    space_id=space_id,
                    uri=uri,
                    title=title or Path(uri).name or uri,
                    content_hash=content_hash,
                    raw_content=content,
                    file_size_bytes=len(content.encode("utf-8")),
                    metadata={**(metadata or {}), "kind": kind},
                )
            vectors = await self.embedding_provider.embed(
                [draft.content for draft in drafts], trace_id=None
            )
            for draft, vector in zip(drafts, vectors):
                chunk_meta = {
                    "kind": kind,
                    "content_hash": content_hash,
                }
                if metadata:
                    for key, value in metadata.items():
                        chunk_meta.setdefault(key, value)
                await repos.artifacts.add_chunk(
                    space_id=space_id,
                    artifact_id=artifact.id,
                    chunk_index=draft.chunk_index,
                    content=draft.content,
                    token_count=draft.token_count,
                    line_start=draft.line_start,
                    line_end=draft.line_end,
                    embedding=vector,
                    metadata=chunk_meta,
                )
            return {
                "artifact_id": artifact.id,
                "chunk_count": len(drafts),
                "skipped": False,
                "content_hash": content_hash,
                "space_id": space.id,
                "uri": uri,
            }

    async def ingest_code_file(
        self,
        space_id: str,
        *,
        path: str,
        content: str,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """代码文件入库（按行号切片，供 `path:line_start-line_end` 引用）。"""
        return await self.ingest_document(
            space_id,
            uri=path,
            title=Path(path).name,
            content=content,
            kind="code",
            metadata=metadata,
        )

    async def ingest_directory(
        self,
        space_id: str,
        directory: str | Path,
        *,
        max_files: int = 200,
        max_file_bytes: int = 400_000,
        extensions: set[str] | None = None,
    ) -> dict[str, Any]:
        """把一个本地目录（代码仓库）批量入库。"""
        root = Path(directory).expanduser().resolve()
        if not root.is_dir():
            raise FileNotFoundError(f"目录不存在: {root}")
        allowed = extensions or _CODE_EXTENSIONS
        files: list[dict[str, Any]] = []
        skipped: list[str] = []
        for path in sorted(root.rglob("*")):
            if len(files) >= max_files:
                break
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if any(part.startswith(".") for part in path.relative_to(root).parts):
                continue
            if path.suffix.lower() not in allowed:
                continue
            if path.stat().st_size > max_file_bytes:
                skipped.append(rel)
                continue
            try:
                content = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                skipped.append(rel)
                continue
            result = await self.ingest_code_file(space_id, path=rel, content=content)
            files.append({"path": rel, **result})
        return {"root": str(root), "files": files, "skipped": skipped, "count": len(files)}

    async def reindex_space(
        self,
        space_id: str,
        *,
        chunk_size: int | None = None,
        chunk_overlap: int | None = None,
        artifact_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """对空间内全部（或指定）文档重新切块并重算向量，保留原始 artifact 内容。"""
        space = await self.get_space(space_id)
        size = int(chunk_size or space.config.get("chunk_size") or self.settings.chunk_size)
        overlap = int(
            chunk_overlap if chunk_overlap is not None
            else (space.config.get("chunk_overlap") or self.settings.chunk_overlap)
        )
        target_ids = set(artifact_ids or [])
        stats: dict[str, Any] = {
            "space_id": space_id,
            "artifacts": 0,
            "chunks": 0,
            "removed_chunks": 0,
            "skipped": 0,
            "chunk_size": size,
            "chunk_overlap": overlap,
            "details": [],
        }
        async with self.database.session() as session:
            repos = Repositories(session)
            artifacts = await repos.artifacts.list_artifacts(space_id)
            for artifact in artifacts:
                if target_ids and artifact.id not in target_ids:
                    continue
                content = sanitize_text(artifact.raw_content or "")
                stats["artifacts"] += 1
                if not content.strip():
                    stats["skipped"] += 1
                    continue
                drafts = chunk_text(content, size=size, overlap=overlap)
                removed = await repos.artifacts.delete_artifact_chunks(artifact.id)
                stats["removed_chunks"] += removed
                vectors = await self.embedding_provider.embed(
                    [draft.content for draft in drafts], trace_id=None
                )
                for draft, vector in zip(drafts, vectors):
                    chunk_meta = {
                        "kind": artifact.kind,
                        "content_hash": artifact.content_hash,
                        "reindexed": True,
                    }
                    await repos.artifacts.add_chunk(
                        space_id=space_id,
                        artifact_id=artifact.id,
                        chunk_index=draft.chunk_index,
                        content=draft.content,
                        token_count=draft.token_count,
                        line_start=draft.line_start,
                        line_end=draft.line_end,
                        embedding=vector,
                        metadata=chunk_meta,
                    )
                stats["chunks"] += len(drafts)
                stats["details"].append(
                    {
                        "artifact_id": artifact.id,
                        "uri": artifact.uri,
                        "removed_chunks": removed,
                        "new_chunks": len(drafts),
                    }
                )
        return stats

    # ------------------------------------------------------------------ 检索

    async def search(
        self,
        space_ids: list[str],
        query: str,
        *,
        top_k: int | None = None,
        artifact_ids: list[str] | None = None,
        options: SearchOptions | None = None,
        trace_id: str | None = None,
    ) -> list[RetrievedChunk]:
        """在指定空间集合内执行 Dense + BM25 混合检索。

        融合方式：对两路分数各自 min-max 归一化后加权求和（默认各 0.5），
        再按融合分数倒序返回 top_k；`SearchOptions` 可覆盖权重、过滤并启用 rerank。
        """
        if not space_ids or not query.strip():
            return []
        opts = options or SearchOptions()
        top_k = top_k or opts.top_k or self.settings.retrieval_top_k
        dense_weight = (
            opts.dense_weight if options is not None else self.settings.dense_weight
        )
        bm25_weight = (
            opts.bm25_weight if options is not None else self.settings.bm25_weight
        )
        if dense_weight + bm25_weight <= 0:
            dense_weight, bm25_weight = 0.5, 0.5
        target_artifact_ids = opts.artifact_ids or artifact_ids
        query_vec = (await self.embedding_provider.embed([query], trace_id=trace_id))[0]
        query_tokens = tokenize(query)
        # 向量候选集上限：避免全表 ORDER BY distance 拉回全部切片（top_k × 重排倍数 × 余量）
        candidate_limit = max(top_k * max(1, self.settings.rerank_recall_multiplier) * 20, 200)
        async with self.database.session() as session:
            repos = Repositories(session)
            matched = await repos.artifacts.search_chunks(
                space_ids, query_vec, artifact_ids=target_artifact_ids, limit=candidate_limit
            )
        if not matched:
            return []
        if opts.space_type or opts.tenant_id:
            matched = [
                (chunk, artifact, score)
                for chunk, artifact, score in matched
                if (not opts.space_type or chunk.kind == opts.space_type)
                and (
                    not opts.tenant_id
                    or artifact.space_id is not None
                )
            ]
        rows: list[tuple[ChunkRow, ArtifactRow]] = [
            (chunk, artifact) for chunk, artifact, _ in matched
        ]
        dense_scores: list[float] = [float(score) for _, _, score in matched]
        bm25_scores = self._bm25(rows, query_tokens)
        dense_norm = _minmax(dense_scores)
        bm25_norm = _minmax(bm25_scores)
        fused = [
            dense_weight * dense_norm[i] + bm25_weight * bm25_norm[i]
            for i in range(len(rows))
        ]
        # 双路都为 0 的切片直接丢弃，避免无关噪声进入证据池
        ranked = sorted(
            (
                (fused[i], dense_scores[i], bm25_scores[i], rows[i])
                for i in range(len(rows))
                if dense_scores[i] > 0.0001 or bm25_scores[i] > 0.0001
            ),
            key=lambda item: item[0],
            reverse=True,
        )
        # 可选 rerank：召回 top_k×multiplier 后送 L1 /v1/rerank 重排再截断
        use_rerank = self.settings.rerank_enabled if opts.rerank is None else opts.rerank
        if use_rerank and len(ranked) > 1:
            reranked = await self._rerank(
                query,
                [item[3][0].content for item in ranked], 
                top_n=top_k,
                model=opts.rerank_model or self.settings.rerank_model,
                trace_id=trace_id,
            )
            if reranked is not None:
                reordered = [ranked[idx] for idx, _ in reranked if idx < len(ranked)]
                ranked = reordered[:top_k] if reordered else ranked[:top_k]
            else:
                ranked = ranked[:top_k]
        else:
            ranked = ranked[:top_k]
        results: list[RetrievedChunk] = []
        for fused_score, dense, bm25, (chunk, artifact) in ranked:
            results.append(
                RetrievedChunk(
                    chunk_id=chunk.id,
                    space_id=chunk.space_id,
                    artifact_id=chunk.artifact_id,
                    content=chunk.content,
                    uri=artifact.uri,
                    title=artifact.title or artifact.uri,
                    line_start=chunk.line_start,
                    line_end=chunk.line_end,
                    dense_score=round(dense, 6),
                    bm25_score=round(bm25, 6),
                    score=round(fused_score, 6),
                    metadata={"kind": chunk.kind},
                )
            )
        return results

    async def _rerank(
        self,
        query: str,
        documents: list[str],
        *,
        top_n: int,
        model: str,
        trace_id: str | None = None,
    ) -> list[tuple[int, float]] | None:
        """经 L1 `/v1/rerank` 重排；不可用/未配置时返回 None（调用方按融合分截断）。"""
        if self.llm_client is None or not model:
            import logging

            logging.getLogger(__name__).warning(
                "rerank_skipped event=degrade component=rerank reason=no_rerank_client_or_model "
                "fallback=fused_score trace_id=%s",
                trace_id,
            )
            return None
        try:
            results = await self.llm_client.rerank(
                query, documents, model=model, top_n=top_n, trace_id=trace_id
            )
        except Exception as exc:  # noqa: BLE001 - 失败降级
            import logging

            logging.getLogger(__name__).warning(
                "rerank_failed event=degrade component=rerank reason=%s "
                "fallback=fused_score trace_id=%s",
                str(exc)[:200],
                trace_id,
            )
            return None
        return [
            (int(item.get("index", 0)), float(item.get("relevance_score", 0.0)))
            for item in results
        ]

    def _bm25(
        self,
        rows: list[tuple[ChunkRow, ArtifactRow]],
        query_tokens: list[str],
    ) -> list[float]:
        if not query_tokens:
            return [0.0] * len(rows)
        docs = [tokenize(chunk.content) for chunk, _ in rows]
        n_docs = len(docs)
        avg_len = sum(len(doc) for doc in docs) / max(1, n_docs)
        df: dict[str, int] = {}
        for doc in docs:
            for token in set(doc):
                df[token] = df.get(token, 0) + 1
        k1 = self.settings.bm25_k1
        b = self.settings.bm25_b
        scores: list[float] = []
        for doc in docs:
            length = len(doc) or 1
            tf: dict[str, int] = {}
            for token in doc:
                tf[token] = tf.get(token, 0) + 1
            score = 0.0
            for token in query_tokens:
                freq = tf.get(token, 0)
                if freq == 0:
                    continue
                n_q = df.get(token, 0)
                idf = math.log(1 + (n_docs - n_q + 0.5) / (n_q + 0.5))
                denom = freq + k1 * (1 - b + b * length / avg_len)
                score += idf * (freq * (k1 + 1)) / denom
            scores.append(score)
        return scores


def _minmax(values: list[float]) -> list[float]:
    if not values:
        return []
    lo, hi = min(values), max(values)
    if hi - lo < 1e-9:
        return [1.0 if hi > 0 else 0.0 for _ in values]
    return [(v - lo) / (hi - lo) for v in values]


_SYMBOL_RE = re.compile(r"^(?:def|class|function|func|fn|interface|struct|enum)\s+(\w+)", re.M)


def extract_symbols(content: str) -> list[dict[str, Any]]:
    """轻量符号提取（函数/类定义），供代码空间定位使用。"""
    symbols: list[dict[str, Any]] = []
    for match in _SYMBOL_RE.finditer(content):
        line = content[: match.start()].count("\n") + 1
        symbols.append({"name": match.group(1), "line": line, "kind": "symbol"})
    return symbols


__all__ = [
    "SpaceEngine",
    "SearchOptions",
    "SpaceNotFoundError",
    "RetrievedChunk",
    "extract_symbols",
    "chunk_text",
    "embed_text",
    "cosine_similarity",
    "tokenize",
    "count_tokens",
]
