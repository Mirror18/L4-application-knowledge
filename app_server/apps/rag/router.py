"""RAG 空间语义路由：在候选空间中按描述/名称与查询的语义相关度排序选择。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app_server.core.models.space import SpaceRead
from app_server.core.spaces.embeddings import cosine_similarity, embed_text
from app_server.core.spaces.text import tokenize


@dataclass
class RoutedSpace:
    space: SpaceRead
    score: float
    reason: str


def _lexical_overlap(query: str, text: str) -> float:
    q = set(tokenize(query))
    t = set(tokenize(text))
    if not q or not t:
        return 0.0
    return len(q & t) / len(q)


def route_spaces(
    query: str,
    spaces: list[SpaceRead],
    *,
    dim: int = 256,
    max_spaces: int = 3,
) -> list[RoutedSpace]:
    """按语义 + 词面相关度为候选空间打分并返回前 `max_spaces` 个（本地哈希嵌入）。

    打分 = 0.6 * 向量余弦 + 0.4 * 词面覆盖率（名称 + 描述 + 配置关键词）。
    """
    if not spaces:
        return []
    query_vec = embed_text(query, dim)
    routed: list[RoutedSpace] = []
    for space in spaces:
        text = _space_text(space)
        semantic = cosine_similarity(query_vec, embed_text(text, dim))
        lexical = _lexical_overlap(query, text)
        score = round(0.6 * semantic + 0.4 * lexical, 6)
        reason = "semantic" if semantic >= lexical else "lexical"
        routed.append(RoutedSpace(space=space, score=score, reason=reason))
    routed.sort(key=lambda item: item.score, reverse=True)
    return routed[:max_spaces]


async def route_spaces_async(
    query: str,
    spaces: list[SpaceRead],
    *,
    embedding_provider: Any,
    max_spaces: int = 3,
) -> list[RoutedSpace]:
    """异步版空间路由：向量由 EmbeddingProvider 生成（与检索同一嵌入空间）。"""
    if not spaces:
        return []
    texts = [_space_text(space) for space in spaces]
    vectors = await embedding_provider.embed([query, *texts])
    query_vec, space_vecs = vectors[0], vectors[1:]
    routed: list[RoutedSpace] = []
    for space, vec, text in zip(spaces, space_vecs, texts):
        semantic = cosine_similarity(query_vec, vec)
        lexical = _lexical_overlap(query, text)
        score = round(0.6 * semantic + 0.4 * lexical, 6)
        reason = "semantic" if semantic >= lexical else "lexical"
        routed.append(RoutedSpace(space=space, score=score, reason=reason))
    routed.sort(key=lambda item: item.score, reverse=True)
    return routed[:max_spaces]


def _space_text(space: SpaceRead) -> str:
    return " ".join(
        filter(
            None,
            [
                space.name,
                space.description or "",
                str(space.config.get("keywords") or ""),
                space.space_type,
            ],
        )
    )


__all__ = ["RoutedSpace", "route_spaces", "route_spaces_async"]
