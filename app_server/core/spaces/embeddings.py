"""本地确定性哈希向量（Hashing Trick Embedding）。

不依赖外部 embedding 服务即可完成 Dense 检索；
向量维度可配置（默认 256），余弦相似度计算 O(dim)。
"""

from __future__ import annotations

import hashlib
import math

from app_server.core.spaces.text import tokenize


def _hash_index(token: str, dim: int) -> tuple[int, float]:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    value = int.from_bytes(digest, "big")
    index = value % dim
    sign = 1.0 if (value >> 63) & 1 else -1.0
    return index, sign


def embed_text(text: str, dim: int = 256) -> list[float]:
    """把文本映射为 L2 归一化的稠密向量。"""
    vector = [0.0] * dim
    for token in tokenize(text):
        index, sign = _hash_index(token, dim)
        vector[index] += sign
    norm = math.sqrt(sum(component * component for component in vector))
    if norm == 0:
        return vector
    return [round(component / norm, 6) for component in vector]


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """余弦相似度（向量可能已归一化，仍做安全除零保护）。"""
    if not a or not b:
        return 0.0
    length = min(len(a), len(b))
    dot = sum(a[i] * b[i] for i in range(length))
    norm_a = math.sqrt(sum(a[i] * a[i] for i in range(length)))
    norm_b = math.sqrt(sum(b[i] * b[i] for i in range(length)))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)
